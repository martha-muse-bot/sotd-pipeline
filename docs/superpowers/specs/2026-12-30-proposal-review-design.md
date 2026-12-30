# Reviewing proposed soaps: design

**Why:** confirming that dozens of new soaps a month are real means opening every proposed link by
hand. In December 2026, 13 of 48 links were dead.

**What:** the existing Agent Review panel checks the links itself and shows each soap next to its
page title and photo, so that accepting or rejecting takes a glance.

## Rules

- Each link is opened once, at most two at a time per site, only for proposals still open.
- **Confirmed:** the page title names the scent, or a store lists the shaving soap in the local store
  index. A listing is proof enough even if the link is dead, and so is one that a web search still
  shows (`seen_title`) after the store dropped it.
- A page on the Wet Shaving Database is never confirmation, because its entries are user-submitted.
  Such soaps get another search.
- A dead link or a page that does not name the scent means "search again", never "reject".
- A page that refuses automated visits is "couldn't check"; the link is there to open by hand.
- Photos load from the store's page while reviewing. Only the link is saved: in the
  proposal file and, once accepted, as a comment next to the scent in `soaps.yaml`.
- Soaps already in the catalog are hidden. Accept adds the scent, and the brand if it is new, and leaves every
  other line of the catalog as it is, comments included.

## Approaches

- **Extend the Agent Review panel (chosen):** it already lists, accepts and rejects proposals.
- **A generated HTML file:** no server needed, but it could not save decisions.
- **Shopify's Global Catalog:** fast, but its terms allow only shopper experiences.

## Editing a soap before accepting it

Each open soap card has its brand, scent, format and patterns as inputs, with at least one pattern. **Test** applies the edited
entry to a temporary copy of the catalog and runs the real matcher (`/preview-entry`). It shows the
exact lines that Accept will add, whether the post it came from matches, which of the month's posts
change, and confirmed entries of other soaps that the patterns also fit. Invalid patterns, and
patterns that fit any text, are refused. A reviewed card stays in place until the page is reopened.
