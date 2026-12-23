/** Ctrl/Cmd-K command palette. Searches only data already loaded in the app plus
 * static destinations, so it never issues unbounded queries. */
import { useEffect, useMemo, useRef, useState } from "react";
import { CornerDownLeft, Search } from "lucide-react";

export interface PaletteItem {
  id: string;
  label: string;
  group: string;
  hint?: string;
  run: () => void;
}

export function CommandPalette({ items, onClose }: { items: PaletteItem[]; onClose: () => void }) {
  const [q, setQ] = useState("");
  const [active, setActive] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    inputRef.current?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  const filtered = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const rows = needle
      ? items.filter((i) => `${i.label} ${i.group} ${i.hint ?? ""}`.toLowerCase().includes(needle))
      : items;
    return rows.slice(0, 40);
  }, [q, items]);

  const groups = useMemo(() => {
    const out = new Map<string, PaletteItem[]>();
    filtered.forEach((i) => {
      out.set(i.group, [...(out.get(i.group) ?? []), i]);
    });
    return [...out.entries()];
  }, [filtered]);

  useEffect(() => setActive(0), [q]);

  const flat = groups.flatMap(([, rows]) => rows);

  return (
    <div className="scrim" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="palette" role="dialog" aria-modal="true" aria-label="Command palette">
        <div style={{ display: "flex", alignItems: "center", gap: 10, padding: "0 18px", borderBottom: "1px solid var(--border)" }}>
          <Search size={18} color="#767676" />
          <input
            ref={inputRef}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => Math.min(flat.length - 1, a + 1)); }
              if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(0, a - 1)); }
              if (e.key === "Enter" && flat[active]) { flat[active].run(); onClose(); }
            }}
            placeholder="Search teams, prompts, models, traces…"
            style={{ border: 0, borderBottom: "none", padding: "18px 0" }}
            aria-activedescendant={flat[active]?.id}
            role="combobox"
            aria-expanded="true"
            aria-controls="palette-list"
          />
          <span className="kbd">esc</span>
        </div>
        <div className="palette__list" id="palette-list" role="listbox">
          {groups.length === 0 && <div className="empty"><p>No matches for “{q}”.</p></div>}
          {groups.map(([group, rows]) => (
            <div key={group}>
              <div className="palette__group">{group}</div>
              {rows.map((row) => {
                const idx = flat.indexOf(row);
                return (
                  <button
                    key={row.id}
                    id={row.id}
                    role="option"
                    aria-selected={idx === active}
                    className="palette__item"
                    onMouseEnter={() => setActive(idx)}
                    onClick={() => { row.run(); onClose(); }}
                  >
                    {row.label}
                    {row.hint && <small>{row.hint}</small>}
                    {idx === active && <CornerDownLeft size={13} style={{ marginLeft: row.hint ? 6 : "auto" }} />}
                  </button>
                );
              })}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
