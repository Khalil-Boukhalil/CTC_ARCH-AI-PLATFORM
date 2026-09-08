# CTC-ARCH premium UI (v1)

A full visual redesign of the employee-facing platform. The backend, collaboration
system, routing and operations architecture are unchanged; this is a presentation
layer built on top of them.

## Design direction

Architectural, enterprise and restrained. The identity comes from the existing
CTC-ARCH palette — ink navy `#142a3d`, accent blue `#1f5f8b`, bronze `#c8962e` — and
from the serif CTC-ARCH wordmark, which the display type echoes with a system serif
stack rather than a downloaded font. Premium comes from layout, hierarchy, spacing
and state quality, not from decoration: no video, no 3D, no heavy glass, no
continuous animation.

## Where the design system lives

| Surface | File |
| --- | --- |
| Employee platform | `openwebui-custom/frontend/src/ctc-arch.css` |
| Administrator workspace | `admin-dashboard/src/ctc-arch-theme.css` |

Both define the same tokens: brand colours, semantic surfaces, a five-step radius
scale, a seven-step spacing scale, four elevation levels, and two motion durations
(110 ms and 170 ms) on one shared easing curve.

The platform stylesheet also re-tunes Tailwind v4's `--color-gray-*` ramp from fully
desaturated to a cool graphite, and `--color-blue-*` to the CTC-ARCH accent. Because
Tailwind v4 utilities resolve through those custom properties, this restyles every
existing surface in the product from one place, with no markup churn.

## Surfaces

**Login.** A split layout: an ink brand panel with a CSS drafting grid, the gold
rule, and a serif statement of what the platform is; a calm form panel with labelled
fields, a clear focus ring and a single primary action. Collapses to the form panel
alone below 1024 px. Authentication behaviour is untouched.

**Application shell.** The sidebar carries a two-line brand lockup, grouped
navigation labels (*AI Workspace*, *Collaboration*), and a selected state marked by a
bronze edge rule rather than a heavy fill.

**Chat.** A time-of-day greeting, the question "How can CTC-ARCH AI help today?", and
six CTC-ARCH starter prompts (BOQ review, document summary, client email,
specification comparison, project analysis, plain-language explanation). The
composer gets the design system's elevation and focus treatment. Employee messages
keep a quiet bordered surface; assistant replies stay borderless so long answers read
like a document.

**Model selection.** The platform exposes one routed entry point, `ctc-arch-auto`.
It is labelled **CTC-ARCH AI** with an *Auto-routed* badge and the line "CTC-ARCH
selects the right model for each request", so employees are not asked to reason about
model infrastructure. The value sent to the backend is unchanged.

**Shared Projects.** Restructured from one stacked page into a workspace: a project
rail, a project header with role and presence, and tabs for Chats, Files, Members,
Activity and (for administrators) Insights. Shared chats are a full-width thread with
avatars, relative timestamps, mentions, quiet reaction chips that appear on hover,
an understated typing indicator and a live/reconnecting status pill. Activity is a
timeline written in employee language ("Sarah started the shared chat BOQ review"),
not raw audit actions. `window.prompt`/`confirm` were replaced with proper dialogs.

**Insights.** Renders the existing `/admin/collaboration/analytics` payload for
administrators only, and surfaces the backend's own `cost_note` verbatim. Project-level
AI cost is deliberately not displayed, because it is not reliably attributable.

## States

Loading skeletons, empty states for projects, chats, files, notifications and
activity, an archived-project notice, a viewer-access notice, and a connection pill
that shows reconnecting. All are styled from the shared token set.

## Accessibility

One focus treatment across the product (a 2 px accent outline with offset), labelled
form fields, `aria-selected` tabs, `aria-label` on icon-only controls, hover-revealed
controls that also reveal on `:focus-within` and are always visible on touch, and a
`prefers-reduced-motion` block that disables every animation in the sheet.

## Performance

No new runtime dependency, no new font file, no images beyond the existing branding
JPEG. The brand panel's texture is two CSS gradients. Motion is CSS transitions
only, capped at 170 ms. The one added script behaviour is composer auto-sizing.

## Verification

- Production frontend build (`vite build`): clean.
- `svelte-check`: the new Shared Projects page reports zero errors and zero warnings;
  every patched upstream file is at or below its pre-redesign count.
- Backend regression: `test_model_usage`, `test_collaboration_validation`, the
  `ai-router` suite, and the V1/V2/V3 live-container acceptance, AI and load tests
  all pass — see `docs/collaboration-v2-v3.md` for the command sequence.
