# Frontend

## Responsibilities and state ownership

The React/TypeScript/Vite application presents devices, manuals and private
conversations. It owns navigation, forms, loading/error feedback and provisional
stream state. The backend owns resource access, document publication, final answer
text and citation availability. Browser rendering never establishes authorization.

| Component / controller | Responsibility |
| --- | --- |
| `src/app/App.tsx` | Session restoration, sign-in/registration, invitation fragments and workspace entry |
| `src/app/Workspace.tsx` | History API navigation, shared device/conversation lists, Home entry and screen focus |
| `features/devices/useDevicesController.ts` | Device mutations, upload lifecycle and selected device state |
| `features/devices/useDevicePolling.ts` | Processing-status refresh and stale-response suppression on cleanup |
| `features/chat/useConversationStream.ts` | History hydration, stream lifecycle, draft/status, mounted retry identity |
| `features/chat/ConversationPanel.tsx` | Composer, transcript, initial Home submission and scroll-follow behavior |
| `features/chat/AnswerContent.tsx` | Safe Markdown for drafts and saved assistant text |
| `features/chat/citationPresentation.ts`, `remarkCitations.ts`, `ManualSources.tsx` | Display numbering, inline badges, grouped manual sources and download controls |
| `src/lib/api.ts`, `parsers.ts`, `chatEvents.ts` | HTTP/fetch SSE transport and runtime response validation |

Paths under `features/` are relative to `frontend/src`. The app uses plain CSS,
entering through `src/app/styles.css` and topic styles in `src/app/styles/`.
See [API](08-api.md) and [streaming](09-streaming.md) for backend contracts.

## Session and navigation

Startup restores the session or shows sign-in/registration. The HttpOnly session
cookie is browser-managed; CSRF stays in React memory, with no localStorage
credential. A 401 returns the UI to authentication. Failed sign-out keeps the
workspace unless the server confirms expiry. Pending credentials are disabled;
auth errors receive focus and retain input for retry.

An invitation fragment is previewed before registration. Invalid/expired links
show an error rather than silently creating a new household. Existing signed-in
users are told invitations are for new accounts. Successful invited registration
clears the fragment. Settings provides explicit invitation creation/copying; no
email is sent. Copy failure selects the URL for manual copying. Failed recreation
keeps the previous link, and successful recreation does not revoke older links.

| Screen | Browser path | Responsibility |
| --- | --- | --- |
| Home | `/` | Question entry, optional device, four-device preview and recent conversations |
| Devices | `/devices` | Shared/personal listing |
| Add/edit | `/devices/new`, `/devices/{id}/edit` | Validated device form and optional initial PDF |
| Device details | `/devices/{id}` | Metadata, manuals and device-scoped Ask action |
| Activity | `/activity` | Up to 100 recent private conversations, reopened for follow-ups |
| Settings | `/settings` | Read-only account, household members and invitations |
| Conversation | `/conversations/{id}` | Persistent transcript, composer and sources |

Nginx and Vite support deep links; Back/Forward updates the screen. Route changes
reset the main pane's scroll and focus its heading. New conversation returns to
Home, clears question/device selection and focuses the input without creating an
empty database row. Typing/selecting on Home also creates no row; submission
creates metadata and passes the question once to the new conversation. A device
Ask action preserves context; Home requires no selected device.

Activity groups results by local calendar day (Today/Yesterday/Earlier), newest
updated first, with device context from the authorized device list. Loading,
failed/retry and empty states stay distinct; cached rows survive refresh failures.
The sidebar shares conversation metadata but shows only twelve recent entries.

## Device and manual lifecycle

Devices use household ownership by default; personal labels distinguish private
resources. Ownership is selected at creation and cannot be edited. Forms require
name, manufacturer and category; model/notes/icon/manual are optional. A failed
optional upload does not resubmit an already saved device. The compact 680px form
uses a desktop manufacturer/model row and stacks below 600px.

The icon picker offers fifteen curated Lucide choices with native radio controls,
Escape dismissal and focus restoration. Automatic maps kitchen to microwave,
laundry to washing machine, home electronics to TV, heating/cooling to air
conditioner, and other to plug. Explicit choices survive category changes;
null/missing/unknown string values safely use the category fallback.

Device details show selected icon, identity, ownership, optional notes and Ask/Edit.
The manual panel shows filename, physical page count, size, status and authorized
download. Replacement controls open explicitly and can be hidden again; manual
and device deletion require confirmation. An existing active manual remains shown
while a replacement processes or fails. Long filenames wrap on narrow screens.

PDF PUT requests go directly to presigned storage URLs without app session cookies.
The UI distinguishes uploading/checking from accepted awaiting-processing/processing,
ready and failed states. Retry processing reuses accepted bytes; validation failures
need another upload. While a manual/replacement is awaiting-processing or processing,
a three-second timer refreshes list/selected details. Hidden tabs skip requests;
cleanup clears the timer and ignores late results. No pending work means no timer.
The [ingestion guide](05-ingestion-pipeline.md) defines publication/recovery rules.

## Conversation lifecycle

History loads before sending; a read-only Try again action retries hydration
without submitting a question. The hook ignores a history response after cleanup
and aborts its current stream on unmount. It does not promise provider cancellation.

On send the composer clears, displays the pending user bubble and disables input.
The mounted hook assigns a UUID, retaining it for an identical failed submission.
Status events update progress and clear the previous draft; deltas append text.
Completion replaces provisional text with authoritative history and clears retry
identity. Failure clears the draft, reloads durable history where possible and
restores the question. A successful repeated question receives a fresh ID.
Navigation/reload loses the in-memory retry ID, so inspect history before resending.

`parsers.ts` validates successful sessions, device/manual slots, policies/tickets
and conversation responses as unknown JSON. `chatEvents.ts` uses the same history
validator for completion. Additional fields and legacy absent/null citation sections
are accepted; malformed required fields produce controlled errors, not empty lists
or payload-bearing messages. Invalid completion cannot replace the draft.

## Answer and source rendering

Assistant drafts and saved text share `AnswerContent` (`react-markdown` plus
`remark-gfm`). It supports paragraphs, bounded headings, emphasis, nested lists,
blockquotes, code and tables. Wide tables/code scroll internally. Raw HTML and
remote images are excluded; only HTTP(S) links become clickable, with
`noopener noreferrer`. User text remains literal with original line breaks.

Saved known `[S1]` markers become numbered badges. Numbering follows first
appearance in prose, excluding code/links; repeated references reuse numbers and
metadata-only sources follow cited ones. Unknown markers remain literal. Drafts
have no final citation metadata and keep plain markers until completion.

Sources group by document ID, so identical filenames stay distinct. Each group
shows device/filename, page references and one download action if available.
Unavailable pages remain visible without download controls. Activating a badge
focuses, scrolls to and briefly highlights its source within the same answer;
message-specific DOM IDs prevent collisions. Adjacent badges wrap as a group.
Display numbering never changes persisted labels or backend evidence checks.

## Responsive layout and accessibility

A full-height teal sidebar contains navigation, recent conversations and account
controls. At widths up to 800px it becomes a modal drawer with backdrop, Escape,
focus trap/restoration and an inert main pane. Short viewports can scroll to its
footer. Navigation to a screen focuses the destination; dismissal restores the
opener. Focus styles and reduced-motion handling are included.

Conversations scroll independently above an anchored composer. The input starts
at one line, grows to 144px and then scrolls internally. User bubbles fit their
content and wrap long text. New sends resume scroll following; incoming text
follows only while the reader is within 96px of the bottom. Scrolling upward
pauses following until the reader returns near the bottom.

## Brand assets and development

Three static outlined SVGs ship from `frontend/public/brand`: `logo.svg` for
sign-in/header, `logo-light.svg` for the sidebar, and `mark.svg` for the favicon.
The light variant retains the standard artwork geometry with sidebar colors.
No font or regeneration dependency ships; interface text uses system fonts.

| Color | Value | Use |
| --- | --- | --- |
| Deep teal | `#196b70` | Sidebar, logo and primary controls |
| Soft mint | `#a8d5cd` | Supporting accents and active states |
| White | `#ffffff` | Main canvas, cards and light text |
| Charcoal blue | `#293b4c` | Primary text |

Vite proxies same-origin `/api` in host development; Nginx serves built assets
and proxies the same boundary in containers. See [frontend commands](../frontend/README.md)
and [testing and evaluation](12-testing-and-evaluation.md). Inline PDF preview is not implemented; synthetic browser
captures demonstrate rendering rather than live AI quality or physical-device testing.
