import { type ReactNode, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

const GAP = 6;
const MARGIN = 8;

/**
 * Small "i" button beside a field label. Hover or keyboard focus shows a plain-language explanation;
 * a click (or tap) pins it open until the next click, a click elsewhere or Escape.
 * The tooltip is rendered in a portal with fixed positioning, kept inside the viewport.
 */
export function InfoTip({ text, label }: { text: string; label?: string }) {
  const id = useId();
  const btn = useRef<HTMLButtonElement>(null);
  const tip = useRef<HTMLSpanElement>(null);
  const [hover, setHover] = useState(false);
  const [pinned, setPinned] = useState(false);
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);
  const open = hover || pinned;

  useLayoutEffect(() => {
    if (!open) { setPos(null); return; }
    const place = () => {
      const b = btn.current?.getBoundingClientRect();
      const t = tip.current?.getBoundingClientRect();
      if (!b || !t) return;
      const vw = document.documentElement.clientWidth;
      const vh = document.documentElement.clientHeight;
      const left = Math.min(Math.max(MARGIN, b.left + b.width / 2 - t.width / 2), vw - t.width - MARGIN);
      const below = b.bottom + GAP;
      const top = below + t.height > vh - MARGIN && b.top - GAP - t.height >= MARGIN ? b.top - GAP - t.height : below;
      setPos({ left, top });
    };
    place();
    window.addEventListener("scroll", place, true);
    window.addEventListener("resize", place);
    return () => { window.removeEventListener("scroll", place, true); window.removeEventListener("resize", place); };
  }, [open, text]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { setPinned(false); setHover(false); } };
    const onDown = (e: MouseEvent | TouchEvent) => {
      const t = e.target as Node;
      if (!btn.current?.contains(t) && !tip.current?.contains(t)) { setPinned(false); setHover(false); }
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onDown);
    document.addEventListener("touchstart", onDown);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("touchstart", onDown);
    };
  }, [open]);

  return (
    <>
      <button ref={btn} type="button" className={`info-tip${open ? " open" : ""}`}
              aria-label={label ? `About ${label}` : "More information"} aria-expanded={open}
              aria-describedby={open ? id : undefined}
              onMouseEnter={() => setHover(true)} onMouseLeave={() => setHover(false)}
              onFocus={() => setHover(true)} onBlur={() => { setHover(false); setPinned(false); }}
              onClick={(e) => {
                e.preventDefault();
                e.stopPropagation();
                if (pinned) { setPinned(false); setHover(false); } else setPinned(true);
              }}>
        i
      </button>
      {open && createPortal(
        <span ref={tip} id={id} role="tooltip" className="info-tip-bubble"
              style={pos ? { left: pos.left, top: pos.top } : { left: 0, top: 0, visibility: "hidden" }}>
          {text}
        </span>,
        document.body,
      )}
    </>
  );
}

/** A label followed by its info button, for fields that do not use FormField. */
export function LabelInfo({ htmlFor, label, info, className, children }: {
  htmlFor?: string; label?: string; info?: string; className?: string; children?: ReactNode;
}) {
  return (
    <span className={`label-row${className ? ` ${className}` : ""}`}>
      <label htmlFor={htmlFor}>{children ?? label}</label>
      {info && <InfoTip text={info} label={label} />}
    </span>
  );
}
