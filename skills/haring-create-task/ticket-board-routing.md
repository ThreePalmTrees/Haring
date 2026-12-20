# Ticket board routing

1. Use a complete route already supplied for this request. Otherwise, check `.haring/ticket-board.md` in the project the request concerns, even if the current directory is elsewhere. If the project is unclear, use the current project when applicable. Then check `~/.config/haring/ticket-board.md` for a route that applies. These files are optional.
2. If no saved route applies or details are missing, batch focused reads of available project instructions, global user instructions, and harness memories. Reuse board details already supplied or discovered. Look up only the information still needed to file the item.
3. Use the board's named native create tool when available. Skip project discovery and preflight when the route is complete. Use the configured fallback only if the named tool is unavailable or the native attempt definitively failed before any write could occur.
4. On a confirmed create with a usable identifier, report it and the board link if available. Skip routine readback. After submission, a timeout, lost response, or result without a usable create identifier leaves the outcome unknown. Stop and report the uncertainty. Reconcile what was created before attempting another write.

Honor the user's failure instructions within those create safeguards. When filing fails without user instructions or the route remains absent or unclear, explain what happened and give the ticket text in chat.
