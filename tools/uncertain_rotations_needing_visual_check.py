# History: this file used to list 79 art_series cards the automated audit
# tool (audit_art_rotations.py) flagged as confidently mis-oriented but
# with the 90-vs-270 direction too close a call to trust (direction_margin
# < 0.15) - see that script's own comments for what those numbers mean.
#
# All 79 have since been resolved by hand (fetching all 4 candidate
# rotations directly and checking each by eye - an artist signature or
# Planeswalker watermark reading right-side-up, or failing that physical
# plausibility like buildings standing upright or debris falling down)
# and are now live in MANUAL_ROTATION_OVERRIDES in mtg_wallpapers.py:
#
#   - 2 (Absorbing Man and Titania "83ed4291", Aang and Katara "97189197")
#     were already shipped from an earlier manual pass and are unchanged.
#   - 76 were newly resolved in this pass. 75 of them needed -90, same as
#     every other landscape-shaped art_series crop in this file. The one
#     exception: "5e726740" (Swamp, ADMU-64, Seb McKinnon) turned out to
#     need NO rotation at all - a false positive from the correlation
#     tool, confirmed fine as printed - so it has no override entry.
#
# Nothing is left pending in this file. It's kept only as a record of
# where that batch came from, in case the audit tool gets re-run against
# a newer Scryfall dataset and produces a fresh "uncertain" list.
