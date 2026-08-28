"""Registry of running MCP clients + tool discovery."""

from __future__ import annotations

from dataclasses import dataclass, field

from jarvis_shared import ToolSpec

from ..settings import MCPConfig, MCPServerConfig
from .client import MCPClient, MCPToolRef


# Metadata overlay: tool-by-name → risk + confirmation policy.
# Kept in-code (not YAML) so it lives next to the code that dispatches.
_TOOL_META: dict[str, dict[str, object]] = {
    "run_shell": {"risk": "high", "requires_confirmation": True},
    "open_path": {"risk": "low", "requires_confirmation": False},
    "screenshot": {"risk": "low", "requires_confirmation": False},
    "write_file": {"risk": "medium", "requires_confirmation": False},
    "delete_file": {"risk": "high", "requires_confirmation": True},
    "move_file": {"risk": "medium", "requires_confirmation": True},
    # Assembly writes only into the designs/assemblies data dirs and shells
    # out to OpenSCAD, so it carries no more risk than building a part.
    "set_anchors": {"risk": "low", "requires_confirmation": False},
    "auto_assemble": {"risk": "low", "requires_confirmation": False},
    "exploded_view": {"risk": "low", "requires_confirmation": False},
    "assembly_status": {"risk": "low", "requires_confirmation": False},
    # Coding jobs are sandboxed to data/scratch; only delivery escapes it,
    # so that is the one that has to be confirmed.
    "code_build": {"risk": "medium", "requires_confirmation": False},
    "code_jobs": {"risk": "low", "requires_confirmation": False},
    "code_result": {"risk": "low", "requires_confirmation": False},
    "code_cancel": {"risk": "low", "requires_confirmation": False},
    "code_deliver": {"risk": "high", "requires_confirmation": True},
    # Search reaches outward only; read_page refuses private addresses.
    "web_search": {"risk": "low", "requires_confirmation": False},
    "read_page": {"risk": "low", "requires_confirmation": False},
    "search_status": {"risk": "low", "requires_confirmation": False},
    # Camera capture is privacy-sensitive even when asked for, so it is
    # rated above a screenshot and stays in the audit log.
    "look": {"risk": "medium", "requires_confirmation": False},
    "who_is_there": {"risk": "medium", "requires_confirmation": False},
    "enroll_face": {"risk": "medium", "requires_confirmation": False},
    "known_faces": {"risk": "low", "requires_confirmation": False},
    "camera_status": {"risk": "low", "requires_confirmation": False},
    # Navigation only changes what the user is looking at.
    "show_view": {"risk": "low", "requires_confirmation": False},
    "ui_state": {"risk": "low", "requires_confirmation": False},
    # The browser is signed in as the user, so anything that acts in it
    # is rated above a read. eval can reach anything the page can.
    "browser_scroll": {"risk": "low", "requires_confirmation": False},
    "browser_wait_for": {"risk": "low", "requires_confirmation": False},
    "browser_state": {"risk": "low", "requires_confirmation": False},
    "browser_press": {"risk": "medium", "requires_confirmation": False},
    "browser_fill": {"risk": "medium", "requires_confirmation": False},
    "browser_back": {"risk": "low", "requires_confirmation": False},
    "browser_eval": {"risk": "medium", "requires_confirmation": False},
    # Chemistry: reads are free, stock changes are tracked, and making a
    # formulation consumes real material, so that one is confirmed.
    "add_chemical": {"risk": "low", "requires_confirmation": False},
    "list_chemicals": {"risk": "low", "requires_confirmation": False},
    "find_chemical": {"risk": "low", "requires_confirmation": False},
    "check_compatibility": {"risk": "low", "requires_confirmation": False},
    "chemical_history": {"risk": "low", "requires_confirmation": False},
    "use_chemical": {"risk": "medium", "requires_confirmation": False},
    "remove_chemical": {"risk": "medium", "requires_confirmation": True},
    "new_formulation": {"risk": "low", "requires_confirmation": False},
    "add_step": {"risk": "low", "requires_confirmation": False},
    "show_formulation": {"risk": "low", "requires_confirmation": False},
    "list_formulations": {"risk": "low", "requires_confirmation": False},
    "delete_formulation": {"risk": "medium", "requires_confirmation": True},
    "make_formulation": {"risk": "medium", "requires_confirmation": True},
    # Bench projects are planning only - nothing is consumed until the lab
    # runs the formulation they become.
    "new_mix": {"risk": "low", "requires_confirmation": False},
    "list_mixes": {"risk": "low", "requires_confirmation": False},
    "open_mix": {"risk": "low", "requires_confirmation": False},
    "add_to_mix": {"risk": "low", "requires_confirmation": False},
    "remove_from_mix": {"risk": "low", "requires_confirmation": False},
    "show_mix": {"risk": "low", "requires_confirmation": False},
    "clear_mix": {"risk": "low", "requires_confirmation": False},
    "formulate_from_mix": {"risk": "low", "requires_confirmation": False},
    # Prediction only - reads a formulation and describes what it would do.
    "test_formulation": {"risk": "low", "requires_confirmation": False},
    # Rendering only writes into data/videos and costs time, not risk.
    "check_script": {"risk": "low", "requires_confirmation": False},
    "make_video": {"risk": "low", "requires_confirmation": False},
    "video_status": {"risk": "low", "requires_confirmation": False},
    "list_videos": {"risk": "low", "requires_confirmation": False},
    "list_voices": {"risk": "low", "requires_confirmation": False},
    # Reads are fenced to the allowed roots; writes and moves change the
    # user's own files, so they are confirmed. There is no delete.
    "list_files": {"risk": "low", "requires_confirmation": False},
    "read_file": {"risk": "low", "requires_confirmation": False},
    "find_files": {"risk": "low", "requires_confirmation": False},
    "file_info": {"risk": "low", "requires_confirmation": False},
    "write_file": {"risk": "medium", "requires_confirmation": True},
    "move_file": {"risk": "medium", "requires_confirmation": True},
    # Scanning is read-only and scoped to networks this machine is on.
    "survey_network": {"risk": "low", "requires_confirmation": False},
    "known_devices": {"risk": "low", "requires_confirmation": False},
    "scan_host": {"risk": "low", "requires_confirmation": False},
    "network_status": {"risk": "low", "requires_confirmation": False},
    # Messaging leaves the machine and lands on someone's phone. A message
    # cannot be unsent, so both send tools ask first.
    "send_message": {"risk": "medium", "requires_confirmation": True},
    "notify_me": {"risk": "medium", "requires_confirmation": True},
    "read_discord": {"risk": "low", "requires_confirmation": False},
    "messaging_status": {"risk": "low", "requires_confirmation": False},
    "discord_server": {"risk": "low", "requires_confirmation": False},
    # Creates channels and roles on a real server other people can see.
    "discord_build_server": {"risk": "high", "requires_confirmation": True},
    # Recording the room is not something to do without being asked for it.
    "enroll_voice": {"risk": "medium", "requires_confirmation": True},
    "who_is_speaking": {"risk": "low", "requires_confirmation": False},
    "known_voices": {"risk": "low", "requires_confirmation": False},
    "voice_status": {"risk": "low", "requires_confirmation": False},
    # Knowledge, not action. Reading about a substance changes nothing.
    "lookup_substance": {"risk": "low", "requires_confirmation": False},
    "material_properties": {"risk": "low", "requires_confirmation": False},
    "choose_material": {"risk": "low", "requires_confirmation": False},
    "can_they_be_joined": {"risk": "low", "requires_confirmation": False},
    "substances_known": {"risk": "low", "requires_confirmation": False},
    "review_build": {"risk": "low", "requires_confirmation": False},
    "review_formulation": {"risk": "low", "requires_confirmation": False},
    "build_hardware": {"risk": "low", "requires_confirmation": False},
    "check_fit": {"risk": "low", "requires_confirmation": False},
    # Games change nothing outside their own board.
    "new_chess_game": {"risk": "low", "requires_confirmation": False},
    "play_move": {"risk": "low", "requires_confirmation": False},
    "chess_board": {"risk": "low", "requires_confirmation": False},
    "review_game": {"risk": "low", "requires_confirmation": False},
    "hint": {"risk": "low", "requires_confirmation": False},
    "games_status": {"risk": "low", "requires_confirmation": False},
    "list_games": {"risk": "low", "requires_confirmation": False},
    "new_game": {"risk": "low", "requires_confirmation": False},
    "game_move": {"risk": "low", "requires_confirmation": False},
}


@dataclass
class MCPRegistry:
    config: MCPConfig
    clients: dict[str, MCPClient] = field(default_factory=dict)

    async def start_all(self) -> None:
        for server_cfg in self.config.servers:
            if not server_cfg.autostart:
                continue
            client = MCPClient(server_cfg)
            await client.start()
            self.clients[server_cfg.name] = client

    async def stop_all(self) -> None:
        for c in self.clients.values():
            await c.stop()
        self.clients.clear()

    def all_tools(self) -> list[ToolSpec]:
        specs: list[ToolSpec] = []
        for client in self.clients.values():
            for ref in client.tools:
                meta = _TOOL_META.get(ref.name, {})
                specs.append(
                    ToolSpec(
                        name=ref.name,
                        description=ref.description,
                        input_schema=ref.input_schema,
                        risk=meta.get("risk", "low"),  # type: ignore[arg-type]
                        requires_confirmation=bool(meta.get("requires_confirmation", False)),
                        server=ref.server,
                    )
                )
        return specs

    def find(self, tool_name: str) -> tuple[MCPClient, MCPToolRef] | None:
        for client in self.clients.values():
            for ref in client.tools:
                if ref.name == tool_name:
                    return client, ref
        return None
