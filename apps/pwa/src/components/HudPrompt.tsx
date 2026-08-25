import { useEffect, useRef, useState } from 'react'

/* In-app prompt and confirm.

   Replaces window.prompt and window.confirm, which are not a style choice: a
   native dialog says "localhost:8766 says" in the operating system's own
   chrome, stops the render loop dead, and cannot be reached from the phone
   console in any sensible way. Everything the console asks for should look
   like the console.

   Enter confirms, Escape cancels, and focus lands in the field, so it behaves
   the way the dialog it replaces did. */

interface Props {
  title: string
  value?: string
  placeholder?: string
  confirmLabel?: string
  destructive?: boolean
  onConfirm: (value: string) => void
  onCancel: () => void
}

export default function HudPrompt({
  title,
  value = '',
  placeholder,
  confirmLabel = 'OK',
  destructive = false,
  onConfirm,
  onCancel,
}: Props) {
  const [text, setText] = useState(value)
  const input = useRef<HTMLInputElement>(null)

  useEffect(() => {
    input.current?.focus()
    input.current?.select()
  }, [])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onCancel()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onCancel])

  const accent = destructive ? '#ff4d6a' : '#00d9ff'
  const isConfirm = value === '' && placeholder === undefined && confirmLabel !== 'OK'

  return (
    <div
      className="absolute inset-0 z-50 grid place-items-center bg-[#00060a]/70 backdrop-blur-sm"
      onPointerDown={(e) => { if (e.target === e.currentTarget) onCancel() }}
    >
      <div className="hud-panel hud-clip w-[26rem] max-w-[90vw] p-4">
        <div className="tracking-hud mb-3 text-[10px] uppercase" style={{ color: accent }}>
          {title}
        </div>

        {!isConfirm && (
          <input
            ref={input}
            value={text}
            placeholder={placeholder}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') onConfirm(text.trim())
            }}
            className="mb-4 min-h-9 w-full border border-[#163a46] bg-[#00060a] px-2 text-sm text-[#dcf0f8] outline-none focus:border-[#00d9ff]/70"
          />
        )}

        <div className="flex justify-end gap-2">
          <button
            onClick={onCancel}
            className="border border-[#163a46] px-3 py-1.5 text-xs text-[#86a9b6] transition hover:bg-[#0c222b]"
          >
            Cancel
          </button>
          <button
            onClick={() => onConfirm(text.trim())}
            className="border px-3 py-1.5 text-xs transition hover:bg-[#0c222b]"
            style={{ borderColor: accent, color: accent }}
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  )
}

/** Confirmation with no text field, for destructive actions. */
export function HudConfirm({
  title,
  confirmLabel = 'Delete',
  onConfirm,
  onCancel,
}: {
  title: string
  confirmLabel?: string
  onConfirm: () => void
  onCancel: () => void
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onCancel()
      if (e.key === 'Enter') onConfirm()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onCancel, onConfirm])

  return (
    <div
      className="absolute inset-0 z-50 grid place-items-center bg-[#00060a]/70 backdrop-blur-sm"
      onPointerDown={(e) => { if (e.target === e.currentTarget) onCancel() }}
    >
      <div className="hud-panel hud-clip w-[26rem] max-w-[90vw] p-4">
        <div className="mb-4 text-sm text-[#dcf0f8]">{title}</div>
        <div className="flex justify-end gap-2">
          <button
            onClick={onCancel}
            className="border border-[#163a46] px-3 py-1.5 text-xs text-[#86a9b6] transition hover:bg-[#0c222b]"
          >
            Cancel
          </button>
          <button
            onClick={onConfirm}
            className="border border-[#ff4d6a] px-3 py-1.5 text-xs text-[#ff4d6a] transition hover:bg-[#1a0d13]"
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  )
}
