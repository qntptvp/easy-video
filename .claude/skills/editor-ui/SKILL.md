---
name: editor-ui
description: Layout and interaction rules for the easy-video editor frontend (Next.js, plain CSS). Use before adding or moving any button, panel, control or shortcut in frontend/, and when reviewing editor UI changes.
---

# Editor UI rules (easy-video)

The editor grows one feature at a time. These rules keep it from turning into a wall of
buttons. Full rationale and the layout sketch: `docs/ui-design-proposal.md`.

Before writing Next.js code, read the matching guide in `frontend/node_modules/next/dist/docs/`
(version-matched; see `frontend/AGENTS.md`). Do not rely on memory of older Next.js versions.

## 1. Every control has one home

| Area | Role | Put here |
|---|---|---|
| Left icon rail + panel | Things to **add** | One rail icon per panel (`RAIL` in `Editor.tsx`): Library, Transcript, Captions, Text. A new left panel = a new rail icon, not a tab |
| Preview | **See and place** | Output frame, free elements (move, resize, rotate), small play bar |
| Right panel | **Properties of the one selected thing**, nothing else | `Inspector.tsx`; nothing selected = output settings. No tabs here |
| Timeline | **Time**: cut, order, length | One compact toolbar, track headers left of each lane |
| Top bar | **Whole project** | Undo/redo; right side: shortcuts (keyboard icon, `SHORTCUTS`), `Xuất video` (render, downloads, versions), properties toggle |

If a new control does not fit one role, it is a sign the feature needs rethinking. Do not add a
new floating bar.

Outer pages (everything but `/projects/…`): a navigation column on the left (`SideNav`), then
the page with a `page-head` (h1 + the page's main actions). Long lists scroll inside their own
box; a details or side panel sticks on the right and moves below the main column at 1180 px and
narrower (`docs/outer-pages-ui-proposal.md`).

## 2. Interaction rules

- **One selection** across the editor (clip, track item, caption, text). Selecting one clears the
  others; selected in the timeline means highlighted on the preview and vice versa.
- **Delete/Backspace** deletes the selection (or cuts the marked range). **Esc** clears it.
- **Empty timeline space** (any lane, below the lanes): click = deselect + move the playhead there,
  drag = scrub (`emptyScrub` in `TimelineView.tsx`). Clicking a block selects it; lane headers never seek.
- **Space** or the ▶ button plays. Clicking the preview never plays or pauses (elements are
  dragged there). Clicking empty preview space deselects.
- **Adding**: drag from the left panel to the timeline or preview; at most one `+` per card.
- **Secondary actions** go in the right-click menu (`openContext` in `Editor.tsx`, `ui/ContextMenu`),
  and for library files in the card's `⋯` menu, not new buttons.
- **Drag and drop** from the library: `lib/dnd.ts` (`ASSET_DRAG`); main-track drops snap to clip boundaries.
- **Automatic tools** (silence cut, filler cut, captions from transcript) live in one `Tự động ▾`
  menu and always preview before applying.
- **Every edit is undoable** (it is a timeline operation), so destructive actions need no confirm
  dialog. Things that are not undoable (deleting a file or a render) do confirm.
- **Messages**: one place (bottom corner), never blocking. Errors say what failed and what to do.
- Shortcuts are listed behind `?`, not written across the top bar.
- Drag gestures need a typed alternative: every transform has number fields in the right panel.

## 3. Visual conventions

- Spacing 4 / 8 / 12 / 16 px. Font sizes 11 (secondary), 12 (body), 13 (group heading).
- Buttons 28 px high; icon-only buttons have `aria-label` and `title`. At most one primary (blue)
  button per area. Delete is red.
- One colour per element kind, used the same in timeline lanes, preview selection outline and the
  right panel header: main clip, b-roll, overlay, text, captions, music. Never colour alone: pair
  it with a label or icon.
- Icons: `lucide-react` only (no emoji or arrow characters as icons); `size={14..16}`, `aria-hidden` next
  to a text label. Check the name exists in the installed version before using it.
- Properties of a selected thing go in `components/editor/Inspector.tsx` (sections in the fixed order:
  header, Thời gian, Hình, Nội dung, Âm thanh, Khung). Never add a bar above the timeline.
- Light / dark: the editor (`/projects/…`) is always dark; the outer pages follow the choice
  in their header ("Giao diện": Theo máy by default; `lib/theme.ts`). Colours come from the CSS
  variables, which have a light set under `:root[data-theme="light"]`: never hard-code a page
  colour (hard-coded black/white is only for the video preview).
- Use the shared components in `components/ui/` (`IconButton`, `Field`, `TextField`, `Section`, `Menu`/`MenuItem`)
  and the CSS variables in `app/globals.css` (`--sp-*`, `--fs*`, `--h-control`, `--kind-*`).
  Do not restyle per component. Lane headers: `LaneHead` / `TrackHeader` in `components/editor/`.
- Numbers that change while playing (timecode, durations) use `font-variant-numeric: tabular-nums`.
- Visible `:focus-visible` outline; respect `prefers-reduced-motion`; no `transition: all`.

## 4. Text in the UI

- Vietnamese, sentence case (not Title Case), plain verbs naming what happens: "Tạo phụ đề",
  "Xuất video". The same action keeps the same name in its button, toast and history.
- Loading text ends with `…` ("Đang render…").

## 5. Relation to the other skills here

- `frontend-design`: follow its quality floor and restraint. **Do not** apply its "distinctive
  visual identity" / hero guidance: this is a tool, not a landing page. Keep the existing dark
  editor look unless the user asks for a redesign.
- `web-design-guidelines`: use it to review changed files after each UI step. Project overrides:
  sentence case instead of Title Case; tabs and panel sizes stay in local state / localStorage,
  not the URL; no confirm modal for undoable edits (see above).

## 6. Checklist for a UI change

1. Which area (section 1) owns it? Does an existing menu or panel already fit?
2. Keyboard path and typed alternative exist?
3. Works at 1366×768 and 1920×1080 without overflow?
4. `pnpm lint; pnpm typecheck; pnpm test` pass; run `web-design-guidelines` on the changed files.
