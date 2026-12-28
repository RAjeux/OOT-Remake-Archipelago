# Switch weights and breakable crates

The two Jabu-Jabu weights and the Fire Temple Flame Maze weight cannot
release a drop. Removing those three checks changes the four rolls with
`shuffle_crates=all` in these two suites. The eight rolls with crates off
retain their digests from `../ap_dungeon_logic_v2`. That directory preserves
the previous references, including the original serialized seed fixture.
