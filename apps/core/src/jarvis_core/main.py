"""jarvis-core entrypoint. Runs FastAPI + orchestrator + MCP registry."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import logging as jlog
from .api import arena as arena_api, games as games_api, routines as routines_api, workshop_to_assembly, admin as admin_api
from .api import assembly as assembly_api
from .api import lab as lab_api
from .api import skills as skills_api
from .api import ui as ui_api
from .api import video as video_api
from .api import voice as voice_api
from .api import workshop as workshop_api
from .api import ws as ws_api
from .llm.claude_cli_provider import write_mcp_config
from .llm.factory import build_router
from .llm.router import init_router
from .mcp.registry import MCPRegistry
from .orchestrator import Orchestrator
from .safety.audit import AuditLog
from .safety.budget import BudgetTracker
from .safety.gate import SafetyGate
from .session.memory import ConversationMemory
from .settings import JarvisConfig, SafetyConfig, load
from .voice.character import VoiceCharacter
from .tls import ensure_cert, primary_lan_ip

log = jlog.get(__name__)


def build_app(env, cfg: JarvisConfig, safety: SafetyConfig) -> tuple[FastAPI, Orchestrator, MCPRegistry]:
    jlog.configure(level=cfg.logging.level, json=(cfg.logging.format == "json"))

    audit = AuditLog(cfg.logging.audit_db)

    # The claude_cli provider drives its own tool loop, so it needs Jarvis's
    # MCP servers rendered into the CLI's config format.
    mcp_cfg_path = write_mcp_config(cfg.mcp.servers, "data/mcp-servers.json")

    memory_db = "data/memory.db"
    router_impl = build_router(env, cfg, mcp_config_path=mcp_cfg_path, memory_db=memory_db)
    init_router(router_impl)

    registry = MCPRegistry(cfg.mcp)
    memory = ConversationMemory(window=cfg.session.rolling_window_turns)
    budget = BudgetTracker(audit=audit, config=safety.budget)
    gate = SafetyGate(config=safety, budget=budget)
    orch = Orchestrator(
        router=router_impl,
        registry=registry,
        memory=memory,
        audit=audit,
        budget=budget,
        gate=gate,
        session_cfg=cfg.session,
        safety_cfg=safety,
        memory_db=memory_db,
    )

    app = FastAPI(title="jarvis-core", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.api.cors_origins or ["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    ws_api.set_orchestrator(orch)
    admin_api.set_dependencies(audit, budget, registry)
    app.include_router(ws_api.router)
    app.include_router(admin_api.router)
    app.include_router(voice_api.router)
    app.include_router(workshop_api.router)
    app.include_router(workshop_to_assembly.router)
    app.include_router(games_api.router)
    app.include_router(arena_api.router)
    app.include_router(routines_api.router)
    app.include_router(skills_api.router)
    app.include_router(assembly_api.router)
    app.include_router(ui_api.router)
    app.include_router(lab_api.router)
    app.include_router(video_api.router)
    skills_api.set_registry(registry)

    # Preconfigure STT from config so the first phone request doesn't pick defaults.
    stt_cfg = cfg.voice.stt
    voice_api.get_stt(
        model=stt_cfg.model,
        device=stt_cfg.device,
        compute_type=stt_cfg.compute_type,
        cpu_fallback_model=stt_cfg.cpu_fallback_model,
        language=stt_cfg.language,
        allowed_languages=stt_cfg.allowed_languages,
        min_language_probability=stt_cfg.min_language_probability,
        default_language=stt_cfg.default_language,
    )
    tts_cfg = cfg.voice.tts
    voice_api.get_tts(
        rate=tts_cfg.edge_rate,
        pitch=tts_cfg.edge_pitch,
        volume=tts_cfg.edge_volume,
        consistent_voice=tts_cfg.consistent_voice,
        expressive=getattr(tts_cfg, "expressive", True),
        character=VoiceCharacter.from_config(getattr(tts_cfg, "character", None)),
    )

    @app.on_event("startup")
    async def _startup() -> None:
        try:
            await registry.start_all()
            log.info("mcp.started", servers=list(registry.clients.keys()))
        except Exception as exc:  # noqa: BLE001
            log.warning("mcp.start_failed", error=str(exc))

        # Warm the slow paths in the background so the first request doesn't
        # pay for them: the speech websocket and the Whisper model each cost
        # about a second on first use.
        async def _warm() -> None:
            from .persona import build_system_blocks
            from .voice.tts import get_tts

            await get_tts().prewarm()
            try:
                await voice_api.get_stt().ensure_loaded()
            except Exception as exc:  # noqa: BLE001
                log.warning("stt.prewarm_failed", error=str(exc)[:150])

            # Start the model process and its MCP servers now. Left until the
            # first question, this costs ~8s of that answer.
            provider = router_impl.providers.get(router_impl.active_name)
            starter = getattr(provider, "_ensure_process", None)
            if starter:
                try:
                    system = build_system_blocks(
                        cfg.session.system_prompt, memory_db=memory_db
                    )[0].text
                    await starter(system)
                except Exception as exc:  # noqa: BLE001
                    log.warning("llm.prewarm_failed", error=str(exc)[:150])

        asyncio.create_task(_warm())

        from .proactive import get_engine
        from .tasks import get_watcher

        get_watcher("data/tasks.db").start()
        get_engine("data/reminders.db").start()
        log.info("watchers.started", tasks=True, proactive=True)

    @app.on_event("shutdown")
    async def _shutdown() -> None:
        for provider in router_impl.providers.values():
            closer = getattr(provider, "aclose", None)
            if closer:
                await closer()
        await registry.stop_all()
        log.info("mcp.stopped")

    _mount_console(app)
    return app, orch, registry


def _mount_console(app: FastAPI) -> None:
    """Serve the built PWA from core itself.

    Running the console on its own dev server meant proxying the WebSocket, and
    that proxy silently failed to upgrade over TLS — the UI loaded but could
    never reach core. Serving both from one origin removes the proxy, the
    mixed-content problem, and the second command to remember.
    """
    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles

    dist = Path("apps/pwa/dist")
    if not (dist / "index.html").exists():
        log.warning("console.not_built", hint="cd apps/pwa && pnpm build")
        return

    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{path:path}")
    async def spa(path: str):  # noqa: ANN202
        candidate = dist / path
        if path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(dist / "index.html")

    log.info("console.mounted", dist=str(dist))


def _dual_stack_socket(port: int):
    """A listening socket that accepts IPv4 *and* IPv6 on one port.

    `localhost` resolves to ::1 before 127.0.0.1 on Windows, so an IPv4-only
    listener made every connection attempt IPv6 first, wait for it to time out,
    then retry — about two seconds of dead time on *every request*, which reads
    as a slow assistant rather than a networking fault.

    Binding '::' alone isn't enough: uvicorn leaves IPV6_V6ONLY set, which then
    refuses IPv4 clients outright — including the phone on the LAN. The socket
    has to be built here, with that flag cleared, and handed to uvicorn ready.

    Returns None when IPv6 is unavailable, so the caller can fall back to IPv4.
    """
    import socket

    if not socket.has_ipv6:
        return None
    try:
        sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        sock.bind(("::", port))
        sock.listen(2048)
        sock.set_inheritable(True)
        return sock
    except OSError as exc:
        log.warning("bind.dual_stack_failed", port=port, error=str(exc)[:120])
        return None


async def _serve_both(app: FastAPI, env, log_level: str) -> None:
    """Serve plain HTTP and HTTPS side by side.

    Browsers treat `http://localhost` as a secure context, so on this PC the
    microphone, WebSocket and service worker all work over plain HTTP with no
    certificate and no warnings.

    A phone is not localhost, so it needs TLS — and a self-signed certificate is
    the only option for a bare LAN IP. Accepting that certificate once makes the
    page and its WebSocket work; the service worker stays disabled because
    Chrome refuses to register one on a certificate it does not trust, which
    only costs offline install, not functionality.

    Running both means neither audience pays for the other's constraints.
    """
    # Only the first server runs the lifespan. Running it on both would start
    # the MCP registry twice, and its stdio clients hold anyio cancel scopes
    # that cannot be entered in one task and exited in another — the second
    # teardown crashes the process.
    http_port = env.JARVIS_PORT
    https_port = env.JARVIS_PORT + 1

    plain_sock = _dual_stack_socket(http_port)
    http_cfg = uvicorn.Config(
        app,
        host="0.0.0.0" if plain_sock is None else "::",
        port=http_port,
        log_level=log_level,
    )
    runners: list[tuple[uvicorn.Server, Any]] = [(uvicorn.Server(http_cfg), plain_sock)]

    if env.JARVIS_TLS:
        cert, key = ensure_cert()
        tls_sock = _dual_stack_socket(https_port)
        tls_cfg = uvicorn.Config(
            app,
            host="0.0.0.0" if tls_sock is None else "::",
            port=https_port,
            log_level=log_level,
            ssl_certfile=str(cert),
            ssl_keyfile=str(key),
            lifespan="off",
        )
        runners.append((uvicorn.Server(tls_cfg), tls_sock))

    await asyncio.gather(
        *(
            server.serve(sockets=[sock]) if sock is not None else server.serve()
            for server, sock in runners
        )
    )


def main() -> None:
    env, cfg, safety = load()
    app, _orch, _reg = build_app(env, cfg, safety)

    ip = primary_lan_ip()
    http_url = f"http://localhost:{env.JARVIS_PORT}"
    https_url = f"https://{ip}:{env.JARVIS_PORT + 1}"

    print("\n" + "=" * 58)
    print("  JARVIS is running")
    print("=" * 58)
    print(f"  On this PC :  {http_url}")
    if env.JARVIS_TLS:
        print(f"  On phone   :  {https_url}")
        print("               (accept the certificate warning once)")
    print("=" * 58 + "\n", flush=True)
    log.info("jarvis.ready", pc=http_url, phone=https_url if env.JARVIS_TLS else None)

    try:
        asyncio.run(_serve_both(app, env, cfg.logging.level.lower()))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
