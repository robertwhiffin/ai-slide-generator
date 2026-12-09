# Frontend System Overview

How the React/Vite frontend is structured, how it communicates with backend APIs, and the concepts needed to extend or operate the UI.

---

## Stack & Entry Points

- **Tooling:** Vite + React + TypeScript, Tailwind utility classes, `@dnd-kit` for drag/drop, `@monaco-editor/react` for HTML editing, standard Fetch for API calls.
- **Entrypoint:** `src/main.tsx` wraps `<App />` in `<BrowserRouter>` and injects into `#root`. `src/App.tsx` checks setup status via `/api/setup/status` and shows `WelcomeSetup` if not configured; otherwise wraps the tree in `SessionProvider`, `GenerationProvider`, `ToastProvider`, `AgentConfigProvider`, `TourProvider` and defines routes via React Router v7 — each route renders `AppLayout` (which adds `ProfileProvider`) with `initialView` and optional `viewOnly` props.
- **Env configuration:** `src/services/api.ts` reads `import.meta.env.VITE_API_URL` (defaults to `http://127.0.0.1:8000` in dev, relative URLs in production).

---

## High-Level Layout (`src/components/Layout/AppLayout.tsx`)

```
┌──────────────────────────────────────────────────────────────────────┐
│ Header: title + session metadata + navigation                         │
│ [New Session] [My Sessions] [Profiles] [Deck Prompts] [Slide Styles]        │
│ [Design Systems] [Images] [Help]                                            │
├──────────────┬──────────────┬─────────────────────────────────────────┤
│ Chat Panel   │ Selection    │ Slide Panel                             │
│ (32% width)  │ Ribbon       │ (flex-1)                                │
│              │ (fixed 256px)│                                         │
└──────────────┴──────────────┴─────────────────────────────────────────┘
```

### View Modes & URL Routing

Each page has a dedicated URL. Navigation buttons use `useNavigate()` to change routes. Session routes (`/sessions/:id/edit`, `/sessions/:id/view`) load session data from URL parameters. See [URL Routing](url-routing.md) for full details.

- **New Session** (`/sessions/:id/edit`): The primary slide generation interface
- **Viewer** (`/sessions/:id/view`): Read-only presentation viewer (chat disabled, editing disabled)
- **My Sessions** (`/history`): Session list, restore, rename, delete, and **duplicate** deck (opens the new copy; shared tab does the same after duplicate)
- **Recent Decks** (sidebar): Ten most recent decks via `GET /api/sessions?deck_only=true`
- **Profiles** (`/profiles`): Saved configuration snapshots
- **Deck Prompts** (`/deck-prompts`): Presentation template library management
- **Slide Styles** (`/slide-styles`): Visual style library management (typography, colors, layout)
- **Design Systems** (`/design-systems`): Brand bundle library — tokens, fonts, assets, named templates. See [Design System Library](design-system-library.md)
- **Images** (`/images`): Image library management
- **Help** (`/help`): Documentation and usage guide
- **Admin** (`/admin`): Wrapped in `<RequireAdmin>`. Six tabs — Usage, Feedback, Google Slides, Design System, Slide Style, Judge. The Design System and Slide Style tabs are the **only** place the workspace-wide org default is set
- **Feedback redirect** (`/feedback`): Redirects to `/admin`

The landing page (`/`) now shows the generator directly in pre-session mode.

- **ChatPanel** owns chat history and calls backend APIs to generate or edit slides.
- **SlideViewer** shows the current deck as a flip-through viewer: a thumbnail ribbon on the left selects a slide, the stage in the centre renders one slide at a time, and a collapsible drawer at the bottom surfaces per-slide AI feedback. See [Slide Viewer](slide-viewer.md) for full details.
- **AppLayout** manages shared state:
  - `slideDeck: SlideDeck | null` – parsed slides plus CSS/script metadata
  - `rawHtml: string | null` – exact HTML from the AI for debugging views

---

## Key Concepts

### 1. Session Management

Every user interaction is scoped to a session. `SessionContext` provides session state and the `api.ts` module tracks `currentSessionId`:

```typescript
// src/contexts/SessionContext.tsx
createNewSession()   // Generates local UUID, updates context (callers persist to DB)
switchSession(id)    // Loads existing session from database

// src/services/api.ts
api.setCurrentSessionId()  // Set active session for API calls
api.createSession({ sessionId, title })  // Persist session to database
```

All API calls that modify state require `session_id`. Sessions are persisted to the database immediately when created via the "New Session" button (before navigation). Empty sessions are automatically cleaned up when the next session is created.

### 2. Slide Deck Contract (`src/types/slide.ts`)

```typescript
interface SlideDeck {
  title: string;
  slide_count: number;
  css: string;
  external_scripts: string[];
  scripts: string;
  slides: Slide[];
  html_content?: string;
  version?: number;       // Server-side optimistic lock version from SessionSlideDeck
  created_by?: string;
  created_at?: string;
  modified_by?: string;
  modified_at?: string;
}

interface Slide {
  index: number;
  slide_id: string;
  html: string;
  scripts: string;
  content_hash?: string;              // SHA256 hash of normalized HTML (for verification persistence)
  verification?: VerificationResult;  // LLM as Judge verification (auto-verified, persisted by content hash)
  created_by?: string;
  created_at?: string;   // ISO 8601 timestamp
  modified_by?: string;
  modified_at?: string;  // ISO 8601 timestamp
}
```

Slides are HTML snippets embedded in iframes for preview. Preview and presentation frames use `sandbox="allow-scripts"` without `allow-same-origin`. Browser-side PDF, screenshot-PPTX, Chart.js canvas capture, and DOM-record export use the same opaque sandbox: capture runs inside the frame and returns over `postMessage` (`frontend/src/services/sandboxedExportFrame.ts`). The optional `verification` field stores auto-verification checks (**MLflow LLM-as-judge** by default; **Direct** ChatDatabricks optional via Admin) against tool/source data from the session.

### 3. Viewer Context (`src/contexts/ViewerContext.tsx`)

- Stores `currentIndex` — the 0-based index of the slide currently displayed on the stage
- Exposes `next`, `prev`, `first`, `last`, and `setCurrentIndex` helpers; index is clamped to deck bounds on every write and when the deck shrinks (delete / reorder)
- Also owns drawer view state: `drawerOpen`, `drawerHeight` (clamped 96–480 px), and `activeTab` — all persisted to `localStorage`
- Scoped to a single `SlideViewer` mount via `ViewerProvider`; ChatPanel and other panels do not consume it directly

Conversational slide targeting (asking the AI "go to slide 3") arrives in PRD workstream 7 and will write `setCurrentIndex` from the chat pipeline.

### 4. Generation Context (`src/contexts/GenerationContext.tsx`)

- Tracks `isGenerating` boolean for navigation locking
- Set by `ChatPanel` during streaming, consumed by `AppLayout`
- Disables navigation buttons, AgentConfigBar, and session actions during generation

### 4b. Agent Config Context (`src/contexts/AgentConfigContext.tsx`)

Manages the active agent configuration (tools, slide style, deck prompt). Operates in two modes:

- **Pre-session mode** (no `/sessions/:id/` in URL): Config stored in React state + localStorage. Persists across navigation until a session is created.
- **Active session mode**: Config loaded from backend on session change. Updates synced via `PUT /api/sessions/{id}/agent-config` with optimistic updates (reverts on failure).

```typescript
// Key operations
updateConfig(config)       // Replace full agent config
addTool(tool)              // Add a Genie space or MCP server
removeTool(tool)           // Remove a tool
setStyle(styleId)          // Set slide style
setDeckPrompt(promptId)    // Set deck prompt
saveAsProfile(name, desc)  // Save current config as a named profile (active session only)
loadProfile(profileId)     // Load a profile's config into current session
```

Used by: `AgentConfigBar`, `ChatPanel`.

**Default resolution:** When no stored config exists (new session or first visit), the context resolves defaults for each config field.

| Config Field | localStorage Key | Priority |
|---|---|---|
| Profile | `userDefaultProfileId` | localStorage > server `is_my_default` > server `is_default` |
| Deck Prompt | `userDefaultDeckPromptId` | localStorage only (no server-side default) |

Users set their personal defaults via the "Set as default" button on each settings page. The preference is per-browser and is not synced to the backend.

**The visual-style slot is mutually exclusive, but resolution is entry-path dependent.** A design system and a slide style cannot both apply; when both are present the design system wins and the style is dropped — enforced in the model serializer, the column bind, and a database `BEFORE INSERT OR UPDATE` trigger.

There is **no ordering over the sources that holds on every path.** The context runs a decision tree per entry path, and each returns early: the guards distinguish a field the caller omitted from one it set to `null`, and they read persisted provenance (`style_source`) rather than re-deriving it by comparing an id to the current default. The browser's paths:

| Path | Behaviour |
|---|---|
| **Fresh pre-session surface** | No `localStorage` mirror. Load the selected profile, stamp its provenance, then resolve through `withResolvedStyleSource(config, { isNewSurface: true })`. The session `GET` passes the same flag when the server holds no config for that session. |
| **Stored mirror / restored surface** | The mirror's **existence**, never its content, selects this path — an explicit "Design System: None" is byte-identical to the first-paint placeholder. Resolves without `isNewSurface`, so an absent `style_source` is preserved as the user's choice. Runs only when `design_system_id` or `deck_prompt_id` is missing, and a mirror stamped `'seeded'` clears both guards — with an empty design-system slot it still picks up a later org default. |
| **Default profile** | `profileStyleSource` stamps `'user'` for a profile whose `created_by` is not `system`, or a system profile re-pointed at another style; `'seeded'` only for the server's own profile still holding the style the server seeds. A `'user'` stamp short-circuits every lower default. |
| **New session** | Seeding is the server's (`_apply_org_default_style_source`), per field, and only for fields absent from `model_fields_set`. An explicit `null` is a choice and is left alone. `template_id` is stripped by `_without_template_pin`. |
| **Existing session** | The persisted slot is used as stored. The `GET` sanitizes stale design-system and template **pins** and flags a cleared design system as `design_system_unavailable`; `withResolvedStyleSource` runs only when the server holds no config for the session. |

`withResolvedStyleSource` returns at the first matching guard:

1. `style_source === 'user'` → unchanged (covers "neither a design system nor a style").
2. `!isNewSurface && style_source == null` → unchanged.
3. `design_system_id != null` → unchanged.
4. Personal default design system → claim the slot, clear `slide_style_id`, stamp `'user'`.
5. `slide_style_id != null` **and** a personal default style exists → claim the slot, stamp `'user'`. **Returns before the org default design system is resolved**, so a personal style default can suppress org-default design-system seeding.
6. Org default design system → claim the slot, clear `slide_style_id`, stamp `'seeded'`.
7. Otherwise personal default style (`'user'`), else the server's `is_default` — falling back to `is_system` — style (`'seeded'`).

**Clearing a personal default releases the config slot, not just the localStorage key.** Removing only the key would leave the resolved id in the mirrored config, so guard 3 would short-circuit and the preference below would never take effect. `setUserDefaultDesignSystem(null)` writes `design_system_id: null`, `template_id: null`, `slide_style_id: userPreferredStyleId()` and `style_source: 'user'` **before** dropping the key, so a failed release keeps the preference and a later attempt can retry. The Clear button does not stay visible through that failure — `DesignSystemLibrary` clears its local `userDefaultId` state before awaiting the release and renders the button from that state, so it returns only on remount, re-read from the surviving key. It does **not** rerun lower-default resolution on that surface — the surface now carries `style_source: 'user'`.

**Personal defaults are invisible to MCP.** `create_deck` cannot read per-user localStorage. An explicit `design_system_id` wins; otherwise an explicit `slide_style_id` suppresses implicit org-default design-system seeding; otherwise the org default design system, then the tellr-configured default slide style. Flipping the admin choice therefore affects MCP-initiated decks with no explicit source immediately. For a durable, cross-browser personal default, save a profile carrying the design system and set that profile as your default.

**Server-side, `agent_factory` is a branch, not a fallthrough chain.** It selects the design-system branch when `design_system_id` is present, otherwise the slide-style branch when `slide_style_id` is present. Either lookup is filtered on `is_active = true`, and **a miss leaves the hardcoded `DEFAULT_SLIDE_STYLE`** — an inactive design system does not fall through to the deck's slide style, because that branch is an `elif` and is never evaluated. The constant is not a database row. See [Design System Library §4](./design-system-library.md) for the full cross-surface reference.

### 4c. Profile Context (`src/contexts/ProfileContext.tsx`)

Manages profile CRUD operations and the profile list. Wraps inside `AppLayout` (not app-level) because it's only needed by the profile management page.

```typescript
// Key operations
reload()                   // Refresh profile list from backend
createProfile(data)        // Create new profile
updateProfile(id, data)    // Update profile metadata (name, description)
deleteProfile(id)          // Delete a profile
setDefaultProfile(id)      // Mark profile as default
loadProfile(id)            // Load profile and trigger hot-reload
```

Used by: `ProfileList` on the `/profiles` page.

**How they interact:** `AgentConfigContext` handles the active session's tool/style/prompt configuration. `ProfileContext` handles profile metadata (names, defaults, CRUD). Users save configs as profiles via `AgentConfigContext.saveAsProfile()` and browse/manage profiles via `ProfileContext`.

### 5. Version Check (`src/hooks/useVersionCheck.ts`)

Checks for app updates on load and displays a banner if a newer version is available on PyPI:

```typescript
const { updateAvailable, latestVersion, updateType, dismiss } = useVersionCheck();
```

- **Checks once on app load** - calls `/api/version/check` via direct `fetch` (backend caches PyPI responses for 1 hour)
- **Classifies update type:**
  - `patch`: Only patch version changed (e.g., 0.1.19 → 0.1.20) - redeploy the app
  - `major`: Minor or major version changed (e.g., 0.1.x → 0.2.x) - run `tellr.update()`
- **Dismissable per session** - uses sessionStorage so banner reappears on next visit
- **Fails silently** - version check is non-critical, errors don't affect app functionality

The `UpdateBanner` component displays at the top of the app with different messaging based on update type.

### 6. Chat Responses (`src/types/message.ts`)

- `ChatResponse` includes messages, `slide_deck`, `raw_html`, and optional `replacement_info`
- `ReplacementInfo` rendered via `ReplacementFeedback` to show slide changes

### 7. View Modes

Parsed tiles, rendered raw HTML (`iframe`), and raw HTML text (`<pre>`). Users can compare parser output vs. model output.

### 8. AgentConfigBar (`src/components/AgentConfigBar/AgentConfigBar.tsx`)

The AgentConfigBar replaces the old ProfileSelector and ProfileCreationWizard. It displays the session's current tool configuration as chips and provides controls to:
- **Add/remove tools** (Genie spaces, MCP servers) via the tool discovery endpoint
- **View Genie conversation links** directly from tool chips
- **Select slide style and deck prompt** for the session
- **Save/load profiles** as named configuration snapshots

Configuration is session-bound: changes update the session's `agent_config` JSON column via `PUT/PATCH /api/sessions/{id}/agent-config`.

### 9. Deck Prompt Library (`src/components/config/DeckPromptList.tsx`)

Deck Prompts are reusable presentation templates that guide AI slide generation:

```typescript
interface DeckPrompt {
  id: number;
  name: string;              // e.g., "Quarterly Business Review"
  description: string | null;
  category: string | null;   // e.g., "Report", "Summary", "Analysis"
  prompt_content: string;    // Instructions for the AI
  is_active: boolean;
  created_by: string | null;
}
```

**How they work:**
1. Prompts are managed globally via the **Deck Prompts** page
2. Each session can select one prompt via `agent_config.deck_prompt_id`
3. When generating slides, the selected prompt content is prepended to the system prompt
4. User chat messages combine with the deck prompt for context-aware generation
5. Users can set a personal default prompt via "Set as default" (stored in localStorage as `userDefaultDeckPromptId`); new sessions auto-select it

### 10. Save Points / Versioning (`src/components/SavePoints/`)

Save points allow users to preview and restore previous deck states:

```typescript
// State in AppLayout.tsx
const [versions, setVersions] = useState<SavePointVersion[]>([]);
const [currentVersion, setCurrentVersion] = useState<number | null>(null);
const [previewVersion, setPreviewVersion] = useState<number | null>(null);

// Version key forces React to re-render when switching versions
const versionKey = previewVersion 
  ? `preview-v${previewVersion}` 
  : `current-v${currentVersion || 'live'}`;
```

**Components:**
| Component | Purpose |
|-----------|---------|
| `SavePointDropdown` | Version selection dropdown showing all save points |
| `PreviewBanner` | Indigo banner with "Revert" and "Cancel" buttons during preview |
| `RevertConfirmModal` | Confirmation dialog before deleting newer versions |

**Key behaviors:**
- Save points created on the **backend** immediately after deck persistence (not driven by frontend)
- After auto-verification completes, frontend calls `api.syncVersionVerification()` to backfill scores onto the latest save point
- Maximum 40 save points per session; oldest deleted on overflow
- Preview mode disables chat input and slide editing; chat history from that version is shown
- **Duplicate** (PageHeader): copies the previewed save point when in preview; shows a confirm dialog if preview is older than the latest save point
- Restoring deletes all newer versions permanently
- `setSlideDeckGated` in AppLayout rejects stale `getSlides` responses using server deck version (`deckVersionRef`), preventing race conditions from overwriting edits
- Version dropdown auto-refreshes after any operation that bumps the deck version
- `SlideViewer` uses `key={versionKey}` to force remount on version preview switches

See [Save Points / Versioning](save-points-versioning.md) for full architecture.

### 11. Slide Style Library (`src/components/config/SlideStyleList.tsx`)

Slide Styles control the visual appearance of generated slides:

```typescript
interface SlideStyle {
  id: number;
  name: string;              // e.g., "Databricks Brand"
  description: string | null;
  category: string | null;   // e.g., "Brand", "Minimal", "Dark"
  style_content: string;     // Typography, colors, layout rules
  is_active: boolean;
  created_by: string | null;
}
```

**How they work:**
1. Styles are managed globally via the **Slide Styles** page
2. Each session can select one style via `agent_config.slide_style_id`
3. When generating slides, the selected style content is included in the system prompt
4. Styles define typography (fonts, sizes), colors (brand palette, accents), and layout rules
5. Users can set a personal default style via "Set as default" (stored in localStorage as `userDefaultSlideStyleId`); falls back to server `is_default` then `is_system`

---

## Component Responsibilities

| Path | Responsibility | Backend Touchpoints |
|------|----------------|---------------------|
| `src/components/ChatPanel/ChatPanel.tsx` | Sends prompts via SSE or polling, displays real-time events, loads persisted messages. Its header carries the **Clear chat** button and `ConfirmDialog` (copy in `clearChatCopy.ts`). Each of the user's persisted messages offers **delete** (copy in `deleteMessageCopy.ts`), and a turn-end read gives the panel's messages their ids | `api.sendChatMessage`, `api.getSession` (also supplies `my_permission`), `conversationApi.clearChat`, `conversationApi.deleteMessage`, `conversationApi.listMessages` |
| `src/components/ChatPanel/ChatInput.tsx` | Textarea for composing prompts; accepts an optional `badge?: React.ReactNode` slot above the textarea (currently no caller supplies one) | None (props only) |
| `src/components/ChatPanel/MessageList.tsx` & `Message.tsx` | Renders conversation, collapses HTML/tool outputs; collapses the reviewer's details section of finding requests and the deck-review advisory, and shows a collapsed **Details** disclosure (stage, error, request ID) under an assistant message that carries `details`. `MessageList` wraps each message in a `chat-message-row` and, when given a `deleteAction`, renders the trash button on the user's messages that have an id (the button lives in `MessageList`, not `Message.tsx`). While a turn runs, it shows the stage placeholder (the `progressLabel` from `ChatPanel`, default `Generating slides...`) | None |
| `src/components/SlidePanel/VerificationBadge.tsx` | Rating badge, details popup, feedback UI (thumbs up/down), manual re-verify option | `api.verifySlide`, `api.submitVerificationFeedback` |
| `src/components/SlideViewer/SlideViewer.tsx` | Public entry point for the flip-through viewer. Wraps `ViewerProvider`. Owns keyboard listener, seen-state lifecycle, stage CRUD, and presentation-mode handle. | `api.getSlides`, `api.updateSlide`, `api.deleteSlide`, `api.verifySlide` |
| `src/components/SlideViewer/SlideStage.tsx` | Renders one slide at a time in a sandboxed iframe via `buildSlideDocument`. Handles wheel-paging. When the viewer makes it editable, runs in-place text editing: opens and closes text boxes from the edit bridge's messages, keeps one edit record per slide, sends each save through `onCommitText`, shows the save chip (Saving…, Saved, or Not saved with Retry) and places the format bar. | None directly; saves go through `SlideViewer`'s `handleCommitText` (`api.updateSlide`, then `api.getSlides`) |
| `src/components/SlideViewer/FormatBar.tsx` | Floating Bold, Italic, Underline and (in a list) Add bullet bar over the selection in an open text box. Its mousedown is cancelled so the slide frame keeps focus. | None (props only) |
| `src/services/inlineEdit.ts` | Editing model for in-place text editing (pure DOM, no React): `annotateEditableUnits` marks the editable text and list units, `mergeUnitEdit` sanitises one edited unit, `stripEditAnnotations` gives the HTML that is saved. | None |
| `src/services/editBridgeProtocol.ts` | The `tellr:edit-*` message types between the edit bridge in the slide frame and `SlideStage`, and `parseBridgeMessage`, the strict parser the stage reads every message through. | None |
| `src/components/SlideViewer/SelectionBar.tsx` | Icon bar over a layout selection (Fill, Border, Duplicate, Bring to front, Send to back, Delete; `selection-*` test ids) with the two colour pickers. Presentational; `SlideStage` owns the selection. See [Slide Viewer](slide-viewer.md#hand-layout). | None (props only) |
| `src/components/SlideViewer/stageLayout.ts`, `typingTarget.ts` | Pure helpers for hand layout on the stage (nudge step, bar placement, key-to-command, shared hand colour) and the shared `isTypingTarget` check. | None |
| `src/services/handLayout.ts` | Hand-layout model (pure DOM, no React): the hand properties and markers, `setHandStyles`, `stackingStyles`, `addHandElement`, `duplicateElements`, `deleteElements`, `holdsChart`, `chartScriptGuarded`. Writes the stored slide HTML; nothing here touches the frame. | None; saves go through `handleCommitText` (`api.updateSlide`) |
| `src/services/layoutBridge.ts` | `LAYOUT_BRIDGE_CHUNK`, the in-frame half of hand layout (drag, rectangle, resize handles, snapping, measuring, `edit-apply`), spliced into the edit bridge. | None |
| `src/components/SlideViewer/ThumbnailRibbon.tsx` | Vertical ribbon of scaled thumbnails. Drives slide selection on click. Drag-reorder via `@dnd-kit`. Amber unseen dot per slide with unread findings. | `onReorder` callback to `AppLayout` |
| `src/components/SlideViewer/FeedbackDrawer.tsx` | Collapsible tabbed drawer for per-slide AI findings. Drag-resize handle. Each finding leads with its plain-language message; a per-finding Show details toggle reveals the reviewer's technical note. Apply and Discuss send a chat message asking the AI to apply or discuss the finding (`AppLayout.tsx` `handleApplyFinding` / `handleDiscussFinding`); Dismiss is client-side only. | None (prop callbacks only) |
| `src/utils/loadingMessages.ts` | Rotating messages during LLM calls | None |
| `src/utils/turnProgress.ts` | Validates a graph turn's `turn_progress` snapshot, keeps the newest by `seq`, and computes the stage placeholder text (`describeTurnProgress`, e.g. `Reviewing slide 3…`); types in `src/types/turnProgress.ts` | None (fed by `turn_progress` events from SSE or `api.startPolling`) |
| `src/components/common/Tooltip.tsx` | Lightweight hover tooltip wrapper using Tailwind; appears instantly on hover | None |
| `src/components/AgentConfigBar/AgentConfigBar.tsx` | Session tool configuration bar; add/remove Genie spaces, select style/prompt, save/load profiles | `api.getAgentConfig`, `api.updateAgentConfig`, `api.patchTools` |
| `src/components/AgentConfigBar/GenieDetailPanel.tsx` | Inline panel for viewing and editing a Genie space description before adding or after selecting a tool; supports add and edit modes | None (callback props via `AgentConfigBar`) |
| `src/components/config/DeckPromptList.tsx` | Deck prompt library management: list, create, edit, delete prompts | `configApi.listDeckPrompts`, `configApi.createDeckPrompt`, `configApi.updateDeckPrompt`, `configApi.deleteDeckPrompt` |
| `src/components/config/DeckPromptForm.tsx` | Modal form for creating/editing deck prompts with Monaco editor | None (callback props) |
| `src/components/config/SlideStyleList.tsx` | Slide style library management: list, create, edit, delete styles | `configApi.listSlideStyles`, `configApi.createSlideStyle`, `configApi.updateSlideStyle`, `configApi.deleteSlideStyle` |
| `src/components/config/SlideStyleForm.tsx` | Modal form for creating/editing slide styles with Monaco editor | None (callback props) |
| `src/components/config/DesignSystemLibrary.tsx` | Design system library: list, personal default, delete | `/api/settings/design-systems` |
| `src/components/config/DesignSystemDetailPanel.tsx` | Detail panel: tokens, assets, plus templates and files via their own endpoints | `GET /design-systems/{id}` |
| `src/components/config/DesignSystemUploadDialog.tsx` | Bundle upload | `POST /design-systems/import` |
| `src/components/config/DesignSystemFileBrowser.tsx` | Browse and serve bundle files | `GET /design-systems/{id}/files` |
| `src/components/config/TemplateThumbnail.tsx` | Template picker image; renders a live preview when no stored thumbnail exists | `GET /templates/{id}/thumbnail` |
| `src/components/config/TemplateViewerModal.tsx` | Full-size template preview with paging | `GET /templates/{id}/source` |
| `src/components/config/templatePreviewDoc.ts` | Builds the sandboxed preview document for a template | None (pure) |
| `src/components/Admin/AdminDesignSystemDefault.tsx` | **Admin only.** Sets/clears the workspace org default | `POST /design-systems/{id}/set-default`, `/clear-default` |
| `src/components/UpdateBanner/UpdateBanner.tsx` | Displays update notification when new version available; different messaging for patch vs major updates | None (props only) |
| `src/hooks/useVersionCheck.ts` | Checks PyPI for new versions on app load via direct `fetch`; returns update availability and type | `GET /api/version/check` (direct fetch, not via `api` object) |
| `src/components/SavePoints/SavePointDropdown.tsx` | Version selection dropdown, triggers preview on selection | `api.listVersions`, `api.previewVersion` |
| `src/components/SavePoints/PreviewBanner.tsx` | Indigo banner during preview with revert/cancel actions | None (props only) |
| `src/components/SavePoints/RevertConfirmModal.tsx` | Confirmation dialog before restore (warns about version deletion) | `api.restoreVersion` |
| `src/components/Setup/WelcomeSetup.tsx` | Initial setup screen; collects workspace URL, triggers authentication, verifies configuration | `POST /api/setup/status` |
| `src/components/Admin/AdminPage.tsx` | Admin page with tabs including app-wide Google Slides OAuth **client** credentials | None (delegates to child components) |
| `src/components/ChatPanel/PromptEditorModal.tsx` | Expanded modal editor for composing longer prompts with save and send actions | None (callback props) |
| `src/components/ChatPanel/ErrorDisplay.tsx` | Inline error banner with dismiss button, shown below chat input on API errors | None (props only) |
| `src/components/ChatPanel/LoadingIndicator.tsx` | Animated loading indicator with rotating message, shown during slide edits | None (props only) |
| `src/components/ChatPanel/SelectionBadge.tsx` | Badge in ChatInput showing the current slide selection range with a clear button | None (props only) |
| `src/components/config/GoogleSlidesAuthForm.tsx` | Admin-only Google OAuth client credentials upload/remove | `configApi.uploadGoogleCredentials`, `configApi.getGoogleCredentialsStatus`, `configApi.deleteGoogleCredentials` |
| `src/components/config/GoogleAccountConnection.tsx` | Per-user Google connect / disconnect on Settings | `api.checkGoogleSlidesAuth`, `api.getGoogleSlidesAuthUrl`, `api.revokeGoogleSlidesAuth` |
| `src/components/config/SettingsPage.tsx` | User settings (`/settings`); Google account section | Delegates to `GoogleAccountConnection` |
| `src/components/config/ConfirmDialog.tsx` | Reusable confirmation dialog for destructive actions (deleting profiles, changing defaults) | None (props only) |
| `src/components/config/ContributorsManager.tsx` | Profile sharing UI; add/update/remove contributors (users/groups) with permission levels | `configApi.listContributors`, `configApi.addContributor`, `configApi.updateContributor`, `configApi.removeContributor`, `configApi.searchIdentities` |
| `src/components/DeckContributorsManager.tsx` | Deck (session) sharing UI; add/update/remove contributors with CAN_VIEW/CAN_EDIT/CAN_MANAGE permissions | `configApi.listDeckContributors`, `configApi.addDeckContributor`, `configApi.updateDeckContributor`, `configApi.removeDeckContributor` |
| `src/components/PresentationMode/PresentationMode.tsx` | Full-window slide presentation (opt-in browser fullscreen via F/toolbar) with keyboard navigation; snapshots deck on mount to immunize against parent re-renders; wraps scripts in try/catch for graceful chart failures | None (renders slide HTML in iframe) |
| `src/components/SpecView/SpecView.tsx` | Read-only view of `deck_spec`, toggled with Slides; Discuss hands off to the chat; Export spec downloads Markdown | None (reads the deck in hand) |
| `src/services/deckSpecMarkdown.ts` | Pure, deterministic `DeckSpec` → Markdown, plus the filename | None (pure) |
| `src/utils/downloadFile.ts` | Saves a string as a file through an object URL, with a deferred revoke | None (browser DOM only; no request) |

---

## State & Data Flow

### Initialization

1. `AppLayout` renders with `slideDeck = null`
2. Session created on "New Session" click: `createNewSession()` → `api.createSession({ sessionId })` → `navigate()`

### Generating / Editing Slides

1. User enters prompt in `ChatInput`
2. `handleSendMessage` in `AppLayout` forwards text and an optional `slideContext` supplied by the caller (e.g., a per-slide refine action):
   ```typescript
   // slideContext is passed explicitly by the caller, not derived from SelectionContext
   slideContext = {
     indices: [currentIndex],
     slide_htmls: [currentSlide.html],
   };
   ```
3. `ChatPanel` calls `api.sendChatMessage`, which selects `POST /api/chat/stream` (SSE) locally or `POST /api/chat/async` followed by polling on Databricks Apps:
   ```json
   {
     "session_id": "abc123",
     "message": "...",
     "slide_context": {
       "indices": [0, 1],
       "slide_htmls": ["<div class=\"slide\">...</div>", "..."]
     }
   }
   ```
4. Streamed or polled events update `messages`, `slideDeck`, and `rawHtml`
5. `SlideViewer` reflects the updated deck; `ViewerContext` clamps `currentIndex` to the new deck bounds if a slide was deleted

### Slide Navigation

- **Thumbnail click:** Clicking a thumbnail in `ThumbnailRibbon` sets `currentIndex` in `ViewerContext`; `SlideStage` immediately renders that slide.
- **Wheel on stage:** Scrolling over the stage pages forward or backward one slide per gesture.
- **Keyboard:** Arrow keys, Page Up/Down, Home, End — handled by a `window`-level listener in `SlideViewer` (see [Slide Viewer — Keyboard Model](slide-viewer.md#keyboard-model-and-focus-guard)).
- **Auto-reveal:** When `currentIndex` changes, `ThumbnailRibbon` scrolls the active thumbnail into view.
- **Conversational targeting** (navigate to a specific slide via chat) is forthcoming in PRD workstream 7.

### Slide Operations

| Operation | API Call | Notes |
|-----------|----------|-------|
| **Reorder** | `api.reorderSlides(newOrder, sessionId)` | Optimistic UI with rollback on failure |
| **Delete** | `api.deleteSlide(index, sessionId)` | Returns full updated deck |
| **Edit HTML** | `api.updateSlide(index, html, sessionId)` | Validates `.slide` wrapper |
| **Optimize Layout** | `api.sendChatMessage(sessionId, message, slideContext)` | Sends optimization prompt with slide context; preserves chart scripts automatically via backend |

### Optimize Layout Feature

The optimize layout feature allows users to automatically fix slide overflow issues while preserving chart functionality:

1. **Trigger**: Click the optimize icon (purple maximize button) on any slide tile
2. **Process**: 
   - Sends chat message "optimize layout not to overflow" with explicit instructions to preserve all `<canvas>` elements and their IDs
   - Includes slide HTML as context
   - Backend preserves original scripts for matching canvas IDs during replacement
3. **Result**: 
   - Slide layout is optimized to prevent overflow
   - Chart elements and their IDs are preserved
   - Original chart scripts are automatically re-attached if canvas IDs match
   - Loading state shown during optimization

The optimization prompt explicitly instructs the agent to:
- Preserve ALL `<canvas>` elements exactly (no modification, removal, or ID changes)
- Only adjust spacing, padding, margins, font sizes, and positioning of non-chart elements
- Maintain 1280x720px slide dimensions
- Not modify any chart-related HTML structure

---

## Backend Interface (`src/services/api.ts`)

### Session Endpoints

| Method | HTTP | Path | Request | Returns |
|--------|------|------|---------|---------|
| `createSession` | POST | `/api/sessions` | `{ session_id?, title? }` | `Session` |
| `listSessions` | GET | `/api/sessions` | query: `limit` | `{ sessions, count }` |
| `getSession` | GET | `/api/sessions/{id}` | – | `Session` |
| `renameSession` | PATCH | `/api/sessions/{id}` | query: `title` | `Session` |
| `deleteSession` | DELETE | `/api/sessions/{id}` | – | – |

### Chat & Slide Endpoints

| Method | HTTP | Path | Request | Returns |
|--------|------|------|---------|---------|
| `streamChat` | POST | `/api/chat/stream` | `{ session_id, message, slide_context? }` | SSE stream |
| `submitChatAsync` | POST | `/api/chat/async` | `{ session_id, message, slide_context? }` | `{ request_id }` |
| `pollChat` | GET | `/api/chat/poll/{id}` | query: `after_message_id` | `PollResponse` |
| `sendChatMessage` | – | – | Auto-selects SSE or polling | Cancel function |
| `healthCheck` | GET | `/api/health` | – | `{ status }` |
| `getSlides` | GET | `/api/sessions/{id}/slides` | – | `{ session_id, slide_deck }` |
| `reorderSlides` | PUT | `/api/slides/reorder` | `{ session_id, new_order }` | `SlideDeck` |
| `listVersions` | GET | `/api/slides/versions` | query: `session_id` | `{ versions, current_version }` |
| `previewVersion` | GET | `/api/slides/versions/{n}` | query: `session_id` | `{ version_number, deck, verification_map }` |
| `restoreVersion` | POST | `/api/slides/versions/{n}/restore` | `{ session_id }` | `{ version_number, deck, deleted_versions }` |
| `createSavePoint` | POST | `/api/slides/versions/create` | `{ session_id, description }` | `{ version_number }` |
| `syncVersionVerification` | POST | `/api/slides/versions/sync-verification` | `{ session_id }` | `void` |
| `updateSlide` | PATCH | `/api/slides/{index}` | `{ session_id, html }` | `Slide` |
| `deleteSlide` | DELETE | `/api/slides/{index}` | query: `session_id` | `SlideDeck` |
| `updateSlideVerification` | PATCH | `/api/slides/{index}/verification` | `{ session_id, verification }` | `SlideDeck` |

### Verification Endpoints (LLM as Judge)

| Method | HTTP | Path | Request | Returns |
|--------|------|------|---------|---------|
| `verifySlide` | POST | `/api/verification/{index}` | `{ session_id }` | `VerificationResult` |
| `submitVerificationFeedback` | POST | `/api/verification/{index}/feedback` | `{ session_id, is_positive, rationale?, trace_id? }` | `{ status, message, linked_to_trace }` |
| `getGenieLink` | GET | `/api/verification/genie-link` | query: `session_id` | `{ has_genie_conversation, url?, ... }` |

### Version Check

| Hook | HTTP | Path | Request | Returns |
|--------|------|------|---------|---------|
| `useVersionCheck` | GET | `/api/version/check` | – | `{ installed_version, latest_version, update_available, update_type }` |

The version check is performed via a direct `fetch` call inside the `useVersionCheck` hook (not on the `api` object). It compares the installed `databricks-tellr-app` version against PyPI. The `update_type` is either `"patch"` (redeploy the app) or `"major"` (run `tellr.update()`). Backend caches PyPI responses for 1 hour.

### Export Endpoints

| Method | HTTP | Path | Request | Returns |
|--------|------|------|---------|---------|
| `exportPPTXAsync` | POST | `/api/export/pptx/async` | `{ session_id, slide_deck, chart_images? }` | `{ job_id, status, total_slides }` |
| `pollPPTXExport` | GET | `/api/export/pptx/poll/{id}` | – | `{ status, progress?, error? }` |
| `downloadPPTX` | GET | `/api/export/pptx/download/{id}` | – | `Blob` |
| `exportPptxHuashu` | POST | `/api/export/pptx/editable/huashu/from-html` | `{ session_id }` | `Blob` — **Primary.** The route the Export → PowerPoint button calls |
| `exportPptxEditable` | POST | `/api/export/pptx/editable/from-records` | `{ session_id, … }` | `Blob` — **Fallback** |
| `exportToGoogleSlides` | POST | `/api/export/google-slides/from-huashu` | `{ session_id }` | `{ presentation_id, presentation_url, total_slides, succeeded, failures }` |

**PPTX and Google Slides no longer share one pattern.** Both call the snapshot engine's server-side render first, and Google Slides succeeds in a **single synchronous round-trip** carrying only `session_id`. Both also have a records-pipeline fallback, but they trigger it differently: the **Google** fallback fires only on HTTP `503` (`if (response.status === 503 && slideDeck)` in `api.ts`), while the **PPTX** fallback additionally matches the error text for the pipeline being unavailable or still installing (`hooks/useDeckExport.ts`). The routes answer `503` only where the pipeline cannot run here (`HuashuUnavailableError`). A `429` ("Exports are busy right now. Please try again in a minute."), a `504` (the sidecar ran past its timeout) or a `500` (it failed otherwise) never falls back: the PPTX path shows it in an alert, the Google path in a toast (`AppLayout.tsx`). Client-side chart and DOM extraction happens **only** on the fallback request, not on the primary one.

> **Historical note.** `exportPPTXAsync` / `pollPPTXExport` / `downloadPPTX` above target the LLM code-generation path (`POST /api/export/pptx/async`, `src/services/html_to_pptx.py`). That path is **superseded** and no UI surface reaches it — a repo-wide search finds no caller in the checked-in frontend. That cannot rule out an external caller invoking the route directly. The code still exists but should be treated as legacy. See [Export Features](export-features.md).

### Configuration API (`src/api/config.ts`)

The `configApi` module provides a separate API client for profile and settings management, distinct from the main `api.ts` module. It communicates with `/api/settings/*`, `/api/profiles/*`, and `/api/sessions/*/contributors` endpoints.

**Key areas:**
- **Profiles** – list, update, delete, set default, load, set global permission
- **Genie Spaces** – discover available spaces, lookup, add/update/delete per profile
- **Prompts Config** – get/update per-profile prompt settings
- **Deck Prompts Library** – CRUD for reusable presentation templates
- **Slide Styles Library** – CRUD for visual style definitions
- **Design Systems** – list, detail, bundle import, templates, assets, files, and the admin-only org default. See [Design System Library](design-system-library.md)
- **Google OAuth Credentials** – upload/check/delete app-wide Google credentials (admin)
- **Identities** – search Databricks workspace users and groups
- **Profile Contributors** – manage sharing permissions for profiles
- **Deck Contributors** – manage sharing permissions for decks (sessions)

Errors are thrown as `ConfigApiError` (status + message), separate from the main `ApiError` class.

### Conversation API (`src/api/conversation.ts`)

The `conversationApi` module holds the calls that change or read a session's **conversation** and never change its deck. It throws the main `ApiError` (status + message; the message is the response's `detail` string, or `detail.message`, when it has one), not `ConfigApiError`, so later conversation calls share one error type.

| Method | HTTP | Path | Returns |
|--------|------|------|---------|
| `clearChat(sessionId)` | DELETE | `/api/sessions/{id}/context` | `{ status: 'cleared', session_id, deleted_messages, preserved_message_id }` |
| `deleteMessage(sessionId, messageId)` | DELETE | `/api/sessions/{id}/messages/{message_id}` | `{ status: 'deleted', session_id, message_id, deleted_messages, hidden_message_id }` |
| `listMessages(sessionId, limit?)` | GET | `/api/sessions/{id}/messages` (with `limit`, `?limit=N`, which returns the newest N rows) | `{ session_id, messages: SessionMessage[], count }` |

**Clear chat** is wired in `ChatPanel`:
- **Visibility:** the button shows on every persisted session the user can edit: the session is persisted and `canEditConversation(my_permission)` (`src/utils/conversationPermissions.ts`: `CAN_EDIT` or `CAN_MANAGE`) is true. A Spec is not required. `hasDeckSpec` (which `AppLayout` passes as `!!slideDeck?.deck_spec`) chooses the wording: `CLEAR_CHAT_DIALOG_MESSAGE` and `CLEAR_CHAT_TOOLTIP` when the live deck has a Spec, `CLEAR_CHAT_DIALOG_MESSAGE_NO_SPEC` and `CLEAR_CHAT_TOOLTIP_NO_SPEC` when it has none. The Spec-less wording promises neither a Spec nor that the assistant "carries on" from the slides: on a graph deck with no Spec the architect refuses an edit (`edit_without_spec`). `my_permission` comes from `api.getSession` and is re-read when a browser-local session becomes persisted. After restoring a save point in the same tab the restored deck object carries no Spec, so the Spec-less wording shows until the deck is next loaded from the server (a page reload, or the next reply that returns slides) (see [Save Points](save-points-versioning.md)).
- **Disabled** while a turn is loading, a clear or a message delete is running, the panel is read-only (`disabled`), a save point is being previewed, or there are no messages. A send is ignored while a clear is running.
- **On confirm** it calls `conversationApi.clearChat(sessionId)` and empties the panel's local messages (and its last-replacement feedback). It never calls `onSlidesGenerated` and never refetches slides or resets the Spec. A response that arrives after the user switched session is dropped.
- **Errors** map by HTTP status through `clearChatErrorMessage` (`clearChatCopy.ts`), never by matching the server's detail text: 409 shows the "still running" copy, 403 the "only editors" copy, anything else (including 404) the generic "Couldn't clear the chat" copy. The conversation stays in the panel on any failure.

**Delete a message** is wired in `ChatPanel` and `MessageList`:
- **Visibility:** each of the user's own messages that has an `id` gets a trash button (`data-testid="delete-message-button"`, tooltip and accessible name `DELETE_MESSAGE_TOOLTIP`), shown while its row is hovered or the button has keyboard focus. The action is offered only when the session is persisted and `canEditConversation(my_permission)` is true, and never while a save point is being previewed (there the button is absent, not disabled).
- **Disabled** while a turn is loading, a clear or another delete is running, or the panel is read-only (`disabled`). A disabled button is invisible (`disabled:opacity-0`, which replaces `Button`'s own `disabled:opacity-50`) and shows greyed only while its row is hovered (`group-hover/row:disabled:opacity-50`). A send is ignored, and the chat input and Clear chat are disabled, while a delete is running.
- **On confirm** (a second `ConfirmDialog`, copy in `deleteMessageCopy.ts`) it calls `conversationApi.deleteMessage(sessionId, messageId)` and removes the turn **locally** (`withoutTurn`, `src/utils/conversationTurns.ts`): the user message and every panel message up to the next user message, the same span the backend deletes. It also clears the last-replacement feedback. Nothing is refetched: no slides, no session, no `onSlidesGenerated`, because nothing is undone in the deck. A response that arrives after the user switched session is dropped.
- **Errors** map by HTTP status through `deleteMessageErrorMessage` (`deleteMessageCopy.ts`), never by matching the server's detail text: 409 shows the "still running" copy, 403 the "only editors" copy, 404 the "no longer in this conversation" copy (a delete from a stale second tab is realistic), anything else the generic "Couldn't delete the message" copy. The conversation stays in the panel on any failure.
- **Where the ids come from.** `loadSessionMessages` maps `id: msg.id` from `GET /api/sessions/{id}`. A message sent in this panel is shown before the server stores it, so it has no id until the panel reads the stored conversation when the turn ends: on `complete`, on an `error` event, or on the transport's `onError` (`refreshMessageIds`), on both SSE and polling. The read is `conversationApi.listMessages(sessionId, 200)`, `GET …/messages?limit=200`, which returns the newest 200 rows. `withPersistedUserIds` then gives each id-less user message the id of the persisted user row with identical content, pairing from the newest and never jumping behind a message that already has an id. Content shared by more unsent messages than stored rows is not paired: when more id-less user messages share a text than there are unclaimed persisted user rows with it, some of them were never stored (a send refused with 409, as a double-click on a review finding's **Apply** produces, since `AppLayout` sends the same text twice through the panel's `sendMessage` handle), and the panel cannot tell which. Pairing them anyway could give a refused copy the stored turn's id, and its delete would remove a turn the user did not pick. Those messages offer delete after the next full load. It only adds ids: it never changes content, order or an assistant message, and a failed read or a malformed body changes nothing. A message with no identical row (a send refused before it was stored, an SSE message with images, whose stored text includes the injected image context, or a message older than the newest 200 rows) keeps no id until the next full load, so it offers no delete until then.
- **Known residual: a refused send across tabs.** Counting cannot tell this tab's refused message from the same text stored from another tab on the same session. With one id-less message and one unclaimed row, a send refused in this tab (likely, because the other tab's turn holds the session lock) can, in rare cases, take the other tab's row id, and its delete then removes that tab's turn. It needs two tabs on one session and identical text in both. The exact fix is for `POST /api/chat/async` to return the stored row's id (`user_message_id`) beside `request_id` (it already stores the row before it answers), so a stored send knows its own row and a refused one knows it has none. That touches `chat.py` and `api.ts` and is a follow-up.
- **A late read is dropped.** Each send takes a sequence number (`sendSeqRef`), and a read carries the number of the send whose turn just ended. A read that resolves after a newer send started, or after a session switch, is dropped; otherwise a read for turn N could give turn N's id to turn N+1's message when the prompt is the same ("yes", "try again"), and a delete would then remove the wrong turn. Pairing is idempotent, so the next turn's read pairs everything that is not ambiguous.
- **Upgrade path.** The turn-end read is the one mechanism that covers every ending, because a turn that ends in an `error` event or `onError` sends no `complete`. `complete.metadata` does reach the panel on both transports, so a `metadata.user_message_id` (SSE has the id when it stores the row; polling would look it up by `request_id`) is the upgrade if content pairing ever proves too weak. It does not cover a refused send, which gets no `complete`; `user_message_id` in the `POST /api/chat/async` response (above) does.

### Error Handling

Errors bubble up as `ApiError` (status + message). Common statuses:
- **409 Conflict** – session is processing another request (retry after delay)
- **404 Not Found** – session or resource doesn't exist
- **400 Bad Request** – validation failure (e.g., non-contiguous indices)

---

## User Flow Reference

### Session Configuration
1. **Open generator** – Landing page (`/`) shows the generator directly
2. **Add tools** – Use AgentConfigBar to add Genie spaces or MCP servers
3. **Select style/prompt** – Choose a slide style and optional deck prompt
4. **Save as profile** – Optionally save the configuration as a named profile for reuse

### Slide Generation
1. **Start session** – Load app, session created on first interaction
2. **Generate baseline deck** – Enter prompt, chat panel shows loading, slides appear
3. **Auto-verification** – LLM as Judge automatically verifies each slide against Genie source data
4. **Navigate slides** – Click a thumbnail in the ribbon, wheel over the stage, or use keyboard arrow keys to flip through slides
5. **Review verification** – Click verification badge on the stage toolbar for details, provide feedback (👍/👎)
6. **Refine slides** – Send a follow-up message in the chat panel to edit the deck; the stage reflects changes immediately
7. **Manual adjustments** – Edit HTML via modal, delete/reorder (edited slides auto-re-verify)
8. **View source data** – Click "Genie Data" button in header to open Genie conversation (supports multi-Genie dropdown)
9. **QA raw output** – Compare raw HTML render vs parsed slides

---

## Notes for Contributors & AI Agents

- **Single source of truth:** Backend responses are canonical. Refetch after mutations.
- **Slide rendering:** All slide iframes (stage and thumbnails) go through `buildSlideDocument` in `src/services/slideDocument.ts` — never build raw `srcDoc` strings that bypass it, as that function injects the CSP.
- **Script safety:** `PresentationMode` wraps scripts in try/catch for graceful chart failures.
- **Script preservation:** Backend automatically preserves chart scripts when canvas IDs match during slide replacement (e.g., optimize layout).
- **Visual editing:** text on a slide is edited in place on the stage (`SlideStage.tsx`). The edit bridge is added to the editable stage's document only, by `buildSlideDocument`. Editing is off for read-only viewers and while a turn runs. Charts, images and icons (`canvas`, `svg`, `img`) are not editable. See [Slide Viewer](slide-viewer.md#in-place-text-editing). On Agent decks the stage also lays out by hand: move, resize, fill, add, duplicate, delete and undo, saved through the same chain. See [Slide Viewer](slide-viewer.md#hand-layout).
- **Session scope:** All operations require valid session ID. Handle 409 with retry/wait UX.
- **Loading UX:** `getRotatingLoadingMessage` keeps UI responsive during long LLM calls.
- **Optimize layout:** Preserves chart functionality by maintaining canvas IDs and automatically re-attaching scripts.

---

## Extending / Debugging Checklist

1. **New backend call?** Add to `api.ts`, type response in `src/types`, maintain `ApiError` semantics.
2. **Adding shared state?** Use contexts/hooks like `ViewerContext` to avoid prop drilling.
3. **Instrumenting events?** `ChatPanel` is the choke point for AI interactions.
4. **AI agent automation:** Write `setCurrentIndex` on `ViewerContext` to target a slide programmatically.
5. **Docs sync:** Update this file and related docs when introducing new paradigms.

---

## Cross-References

- [Slide Viewer](slide-viewer.md) – flip-through stage, thumbnail ribbon, AI feedback drawer, keyboard model, scroll semantics
- [Backend Overview](backend-overview.md) – FastAPI routes and agent lifecycle
- [LLM as Judge Verification](llm-as-judge-verification.md) – Auto slide accuracy verification and human feedback collection
- [Real-Time Streaming](real-time-streaming.md) – SSE events and conversation persistence
- [Multi-User Concurrency](multi-user-concurrency.md) – session locking and async handling
- [Slide Parser & Script Management](slide-parser-and-script-management.md) – HTML parsing and Chart.js reconciliation
- [Save Points / Versioning](save-points-versioning.md) – Complete deck state snapshots with preview and restore
- [URL Routing](url-routing.md) – Client-side routing, session URLs, shareable view links