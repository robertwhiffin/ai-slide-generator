# Generating Slides

This guide walks you through creating AI-generated presentations using Databricks Tellr.

## Overview

The slide generation workflow allows you to:
- Create presentations from natural language prompts
- Pull live data from connected Genie Agents
- Iteratively refine slides through conversation
- Export to PowerPoint, PDF, or HTML

## Prerequisites

- Access to the Databricks Tellr application
- A Genie Agent with relevant data (optional, for data-driven slides)

## Step-by-Step Instructions

### Step 01: Open the App

Navigate to the application URL. You'll land directly on the slide generator in pre-session mode, ready to start creating.

![Open the app](images/01-generating-slides/01-app-landing.png)

### Step 02: Configure Tools (Optional)

The AgentConfigBar at the top shows your current tools (Genie agents, etc.). You can add data sources before or after generating slides. Without any Genie agents, the agent runs in prompt-only mode.

![AgentConfigBar](images/01-generating-slides/02-generator-view.png)

### Step 03: Enter Your Prompt

Click in the chat input area at the bottom of the screen.

![Chat input](images/01-generating-slides/03-chat-input-empty.png)

### Step 04: Describe Your Presentation

Type a clear, specific prompt describing what you want:
- Topic and scope
- Number of slides (optional)
- Data to include (if using Genie)
- Any specific requirements

![Prompt entered](images/01-generating-slides/04-chat-input-with-prompt.png)

### Step 05: Send Your Request

Click the **Send** button or press Enter to start generation. A session is created automatically on your first message.

![Send button](images/01-generating-slides/05-send-button-enabled.png)

## Iterating on Your Slides

While your request runs, the chat shows what Tellr is doing — planning the deck, building and reviewing slides, fixing slides the review flags and reviewing the narrative — and slides appear in the right panel as they finish.

Refine slides through follow-up messages in the same session:

| Action | Example Prompt |
|--------|----------------|
| Edit slide contents | "Change title to 'Q4 Results'" |
| Add a slide | "Add a new slide about \{X\} after this one" |
| Regenerate all | "Regenerate all slides with more data" |
| Regenerate one slide | "Regenerate slide 3" |

### If a slide can't be generated

Occasionally one slide fails while the rest of the deck is built. When that happens:

- The chat tells you which slide it was, in plain words, and what to do next. Slide numbers match the thumbnail ribbon, so the first slide is slide 1.
- The failed slide appears in its place as a placeholder, and the other slides are not affected.
- To try again, ask the AI to regenerate it, for example "Regenerate slide 3".
- If the message says a slide is shown without its automatic fix, the slide is still there as first built. Open the **AI feedback** drawer under the slide and choose **Apply** next to an issue to try the fix again.
- Some messages have a collapsed **Details** line underneath. Expand it to see technical information (stage, error and request ID) to share with support.

## Stopping a Generation

While a request runs on an Agent deck, the **Send** button turns into a **Stop** button, and the hint under the box reads "Esc to cancel · Send when this finishes". Click **Stop** or press **Esc** (also while typing in the box) to cancel the request.

You can keep typing in the box while the request runs, and attach images, so your next message is ready. Pressing **Enter** does nothing until the request finishes; then press it again to send.

Stopping is all-or-nothing. Tellr puts the deck and the conversation back as they were before you sent your message: no half-built slides and no partial changes are kept. The one exception is images: any images the request generated stay in your Image Library. If you typed the message, it returns to the box so you can edit it and send it again; it replaces anything you typed while the request ran. A note confirms "Generation cancelled. Nothing was changed."

- If slides are already being built, Tellr asks "Stop generating?" first, because everything built so far is thrown away. **Keep generating** is selected by default; choose **Stop and discard** to cancel.
- If the request fails, Tellr usually undoes it the same way and tells you "Generation failed. Nothing was changed.", with the reason underneath when there is one. A failure is not undone if someone else edited the deck in the meantime, or if it failed after the deck was already finished. The deck then stays as it is, and the chat shows the error.
- If someone else edited the deck after you sent your message, Tellr can't roll it back without losing their edit, so it refuses to stop and the generation carries on.
- While a request runs, the other actions that send a message to the AI, such as **Apply** or **Discuss** on a finding and **Optimize layout**, are unavailable until it finishes.
- Stopping, and typing while a request runs, are not available on decks that use the Legacy engine.

## Clearing the Chat

A long conversation can drift. To start the conversation over without losing your deck, click **Clear chat** at the top of the chat panel, on the right of the "AI Assistant" heading. Clear chat resets the whole conversation; to remove one exchange, see [Deleting a Message](#deleting-a-message).

A confirmation asks "Clear chat?" before anything happens. Confirm with **Clear chat**, or choose **Cancel** to leave everything as it is.

**What is kept:**
- Your slides
- The deck's Spec, if it has one (the **Spec** view beside **Slides**)
- Your save points
- The Graph Version the deck is pinned to (the "Pinned Graph Version" line above the chat). Clearing the chat does not move the deck to a newer version.

**What is deleted:** your conversation on this deck. The chat panel empties, and stays empty after you reload the page.

The assistant carries on from the Spec and the current slides, not from the old conversation. You can send "make slide 3 shorter" straight away. On a deck without a Spec, your slides stay, but the assistant has no Spec and no conversation to go on, so say what you want in full.

**When the button is available:**
- On any saved deck you can edit, whether or not it has a Spec. Viewers do not see it. See [Sharing & Permissions](./08-profile-sharing-permissions.md).
- It is greyed out while a reply is being generated, while you are previewing a save point, while the chat input is read-only, and when the chat is already empty. One exception: if a reply reports a problem part-way, or you click **Apply** or **Discuss** on a review suggestion while a reply is running, the button can become available before the reply has finished. Clearing then shows the "still running" message below, and nothing is cleared.
- It clears **your** conversation only. On a shared deck, each person's conversation is their own, and clearing yours never touches anyone else's.
- If something else is still running on the deck, such as a slide operation or a reply in another tab, you see "Something is still running on this deck. Wait for it to finish, then clear the chat." Your conversation is kept; try again once it finishes.

**Things to know:**
- **It cannot be undone.** The cleared messages do not come back to the chat.
- **Save points keep the chat they were saved with.** Previewing an older save point still shows the conversation as it was then. Restoring a save point does not bring a cleared conversation back.

## Deleting a Message

To remove one exchange from the conversation, hover over one of your messages in the chat panel and click the trash icon beside it. A confirmation asks "Delete this message?" before anything happens. Confirm with **Delete**, or choose **Cancel** to leave everything as it is.

**What is deleted:** your message **and the assistant's replies to it**, up to your next message. That includes any notices the assistant added to the exchange. The messages disappear from the chat panel, and the assistant no longer sees them. They stay gone after you reload the page.

**What is not undone:** the slides and the Spec are **not rolled back**. Whatever the deleted exchange changed stays as it is. If you want that change reversed, ask for it, for example "make slide 3 longer again". Your save points are not touched either.

**The deck's title is kept**, even when you delete your first message. Deleting the first message of a deck hides it instead of removing it, so the deck is still treated as started and its title is not regenerated.

**When the trash icon is available:**
- Only on **your own** messages, only on a saved deck, and only when you can edit the deck. Viewers do not see it. On a shared deck, each person's conversation is their own: you can delete in your conversation, never in the owner's or anyone else's. See [Sharing & Permissions](./08-profile-sharing-permissions.md).
- The trash icon appears only while you hover over the message (or tab to it with the keyboard). While a reply is being generated, while a clear or another delete is running, and while the chat is read-only, it appears greyed out and cannot be clicked. It is not shown at all while you preview a save point.
- One exception: if a reply reports a problem part-way, or you click **Apply** or **Discuss** on a review suggestion while a reply is running, the icon can become clickable before the reply has finished. A click then shows the "still running" message below, and nothing is deleted.
- A message you have just sent can be deleted as soon as its reply has finished. Until then it has no trash icon. If it still has none after the reply, reload the page.
- If something else is still running on the deck, such as a slide operation or a reply in another tab, you see "Something is still running on this deck. Wait for it to finish, then delete the message." Your conversation is kept; try again once it finishes. This can also happen in the moment right after a reply finishes.
- If the message is already gone, for example because you deleted it in another tab, you see "That message is no longer in this conversation. Reload the page to see the current conversation."

**Things to know:**
- **It cannot be undone.** The deleted messages do not come back to the chat, and no placeholder is left in their place.
- **Save points keep the chat they were saved with.** Previewing an older save point still shows an exchange you deleted later. Restoring a save point never brings a deleted exchange back to the chat.
- **Genie Agents keep their own history.** Questions the assistant already put to a Genie Agent stay in that agent's own conversation. Deleting a message does not remove them.

## Choosing the Agent for an MCP Server

When you add or edit an MCP Server in the agent config bar, the panel asks **Which agent uses it?** Pick **Data analyst** for servers that fetch data for charts and tables. Pick **Architect** for servers that fetch other context for planning the slides, such as documents, pages or references. The chip shows the agent after the server name. On an agent-mode deck, Vector Index, Agent Bricks and Model Endpoint tools are marked "not used in agent mode", and **Other tools** offers only Genie Agents and MCP Servers on agent decks.

## Navigating Slides

Click any thumbnail in the ribbon on the left to jump to that slide. You can also use the arrow buttons on the stage, or keyboard arrow keys when the viewer is focused. The current slide is always kept in view in the ribbon.

To refine a specific slide, navigate to it and describe the change in the chat panel — the AI will target the slide you are currently viewing.

### Adding a blank slide

To add a slide yourself, click **New slide** in the toolbar above the slide to put a blank one straight after the slide you are viewing. You can also hover between two thumbnails in the ribbon (or below the last one) and click the **+** that appears, to add a blank slide at that spot. The blank slide uses the deck's own look, so it matches the slides around it, and it is selected as soon as it is added. Both controls appear only when you can edit the deck.

To fill it, ask the assistant, for example "put our pricing on slide 4". The assistant leaves a blank slide as it is until you ask for something on it. While the assistant is working, the buttons are greyed out. If something else is still running on the deck, you will see a message asking you to wait; try again when it has finished.

Slides that have just appeared, whether you added them or the assistant did, are marked **New** for a few seconds.

## Editing text yourself

You can change text on a slide directly, without asking the assistant. Click the text and type. Click anywhere outside it, or press Tab, and the change is saved. The top-right corner of the slide area shows **Saving…**, then **Saved**. If the save fails, it shows **Not saved** with a **Retry** button.

- **Formatting:** select some text to see a small bar with **Bold**, **Italic** and **Underline** buttons. In a bulleted list it also has an **Add bullet** button. On a Mac press ⌘B, ⌘I or ⌘U; on Windows press Ctrl+B, Ctrl+I or Ctrl+U.
- **Font size:** the number in the bar is the size of the selected text. Click it to pick a size, or type one and press Enter. **Default** removes a size you set.
- **Text colour:** click the **A** in the bar to open the colour picker. Pick a colour on the square, set the hue and opacity with the sliders, type a hex value and press Enter, or click one of the deck's own colours under the picker. **Default** removes a colour you set.
- **Lists:** press Enter in a bulleted list to start a new bullet. To remove an empty bullet, press Backspace.
- **Cancelling:** press Escape to undo the changes in the box you are editing. A change you have already clicked away from is saved and stays.
- **Undoing a saved change:** on an Agent deck press ⌘Z (Ctrl+Z on Windows) on the slide to undo, and ⌘⇧Z (Ctrl+Shift+Z) to redo; this works for text you have already clicked away from and for the layout changes below. A saved edit is folded into your latest save point rather than creating a new one, so going back to that save point keeps your edits, and a deck started in Legacy mode has no undo for a saved text edit. Inserting, deleting, reordering or duplicating a slide still creates its own save point. To go back to an earlier save point, open the **Save Point** menu, pick the version you want, and choose **Revert to This Version**.
- **When you cannot edit:** text cannot be edited while the assistant is working on the deck, or if you can only view the deck.
- **Not editable:** charts, images and icons.

## Moving and resizing things yourself

On a deck made with the Agent, you can also lay a slide out by hand: move things, change their size or colour, and add or remove boxes. The slide's own layout does not shift to fill the gap. Everything you do is saved as you go, and the assistant keeps it unless you ask it to change it.

- **Move:** press on a part of the slide and drag. To move a box rather than the text in it, grab the box's own edge or padding, or draw a rectangle (below). Nothing can be dragged off the slide. Hold **Alt** while dragging to switch off snapping; otherwise edges and centres snap to the slide's edges and to other parts.
- **Select several:** drag on the empty background to draw a rectangle round the parts you want, or hold ⌘ (Mac), Ctrl (Windows) or Shift while you click to add a part or take it out again. Drag any of them to move them all together. You can select up to 20 parts.
- **Resize:** select one part and drag a handle on its outline. Its neighbours stay where they are, and the part grows over them. Dragging a corner keeps the shape of an image or icon.
- **Nudge:** with something selected by one of these gestures, the arrow keys move it 1 pixel (10 with Shift) instead of changing slide. Press Escape to clear the selection, and the arrows change slide again. Clicking into text to type does not do this.
- **The bar:** next to ✦ Ask Tellr a small bar of icons appears. Hover over an icon to see what it does. **Fill** and **Border** open the colour picker (the deck's own colours first, or any colour, plus **No fill** or **No border**), **Duplicate** copies the selection a little down and to the right, **Bring to front** and **Send to back** change what covers what, and **Delete** removes it. Charts cannot be duplicated, a copy can look slightly different from its original where the deck's design styles that one part on its own, and a chart that cannot be safely removed by hand is left in place with a message asking you to ask Tellr instead.
- **Add:** **Add text box** and **Add box** in the toolbar above the slide put a new text box or a new box in the middle of the slide. A new text box opens with its placeholder text selected, so you can type straight away.
- **Delete:** select something and press Delete or Backspace, or use the bar. Whatever was beside it stays put, so the slide keeps a gap.
- **Undo:** press ⌘Z (Ctrl+Z) to undo, ⌘⇧Z (Ctrl+Shift+Z) to redo.
- **When you cannot:** these tools are available only on Agent decks, only while the assistant is not working, and not if you can only view the deck. A deck started in Legacy mode keeps text editing only. A deck made with an older version of Tellr's assistant gets them only after you press **Start latest**, next to its **Pinned Graph Version** at the top of the chat panel.
- **Exports:** your layout is carried into the PowerPoint, Google Slides and PDF exports. Look over an export of a slide you have laid out by hand before you send it on.

## Asking Tellr about part of a slide

To change one part of a slide, point at it and say what you want. Click the title, a bullet list, a chart or any other part of the slide. It gets an outline, and a **✦ Ask Tellr** button appears next to it. Press the button, type what you want (for example "Make this shorter") and press Enter or **Send**. Tellr changes the slide with those parts in mind.

- **Several parts:** hold ⌘ (Mac) or Ctrl (Windows) while you click to add a part to your choice, or take it out again. You can point at up to 20 parts.
- **Starting again:** click the slide's background, or press Escape, to clear what you pointed at.
- **In the chat:** your message shows what you pointed at in its own words, such as **Slide 4 · “Drukhari”**, or **Slide 4 · 2 items** for several (hover over it to see each one).
- **If the slide changed:** if the slide changed before Tellr got to your request, Tellr tells you it could not find what you pointed at and treats your request as being about the whole slide.
- **Other changes:** if Tellr fixes something else on the slide while making your change, it tells you what.
- **When you cannot ask:** the button is not shown while the assistant is working on the deck, if you can only view the deck, or in a deck started in Legacy mode.
- **Older versions:** Ask Tellr appears only on decks that use the latest version.

## Review Feedback

Each slide is checked as it lands. Anything the review finds appears in the feedback drawer under the slide, and the slide's thumbnail shows an amber dot until you have seen it.

Each point is explained in plain words, with a note on what happened to it: it was fixed automatically, it was not fixed automatically, or it is a judgement call left to you. Click **Show details** under a point to read the reviewer's technical note, and **Hide details** to fold it away again.

For a point that was not fixed, choose what happens next:

- **Apply** asks the agents to fix it.
- **Dismiss** hides it.
- **Discuss** moves it to the chat so you can talk it through first.

Apply and Discuss send the technical note along with your request so the agents have what they need, but the chat keeps it folded under **Reviewer's details**. Click it to read it.

Points about the deck as a whole, such as a gap in the story, repeated points or a missing conclusion, appear as a chat message instead. The reviewer's specifics are folded underneath, under **Reviewer's details**.

## Returning to a Previous Session

To get back to a previous session, click **My Sessions** in the navigation bar. Any session with slides has a **Restore** button that loads it back into the editor.

## Reviewing the Deck Spec

Click **Spec** above the slide viewer to see your presentation's full definition: who it is for, what it argues, how it looks and a brief for every slide. The agents build every slide from it, and it is complete enough that another agent given the spec would build a similar presentation.

It is read-only; click **Discuss** to change it in the chat.

Click **Export spec** to download it as a Markdown file, for review or sharing outside Tellr. The file is named after the title the agents gave the spec, which can differ from the deck name in the header. It holds everything in the Spec view, plus that title, each slide's type and data references, and the data the agents resolved: a summary, each figure with its source, and any gaps they recorded.

## Tips

- **Be specific**: Include topic, audience, and desired outcomes in your prompt
- **Use data queries**: Ask questions about your data, e.g., "Show top 10 customers by revenue"
- **Iterate**: Start simple and refine through follow-up messages
- **Check verification**: Click Verify on slides with data claims to validate accuracy
- **Share your work**: Use the **Share** button to copy a read-only link to your presentation

## Related Guides

- [Saving and Loading Configurations](./02-creating-profiles.md) - Save and reuse configuration snapshots
- [Advanced Configuration](./03-advanced-configuration.md) - Customize prompts and styles
