from codebs.ingestion.gitignore import IgnoreScope, build_scope, is_ignored


def root_scope(*lines: str) -> tuple[IgnoreScope, ...]:
    return (build_scope("", list(lines)),)


def test_file_pattern_matches_at_any_depth():
    scopes = root_scope("*.log")

    assert is_ignored(scopes, "app.log", is_directory=False)
    assert is_ignored(scopes, "sub/deep/app.log", is_directory=False)
    assert not is_ignored(scopes, "app.py", is_directory=False)


def test_directory_only_pattern_matches_directories_not_files():
    scopes = root_scope("generated/")

    assert is_ignored(scopes, "generated", is_directory=True)
    assert not is_ignored(scopes, "generated", is_directory=False)


def test_anchored_pattern_matches_only_at_its_own_level():
    scopes = root_scope("/secret.txt")

    assert is_ignored(scopes, "secret.txt", is_directory=False)
    assert not is_ignored(scopes, "sub/secret.txt", is_directory=False)


def test_nested_scope_applies_only_below_its_folder():
    scopes = (build_scope("pkg", ["*.tmp"]),)

    assert is_ignored(scopes, "pkg/a.tmp", is_directory=False)
    assert is_ignored(scopes, "pkg/deep/b.tmp", is_directory=False)
    assert not is_ignored(scopes, "a.tmp", is_directory=False)
    assert not is_ignored(scopes, "other/a.tmp", is_directory=False)


def test_negation_inside_one_file_re_includes():
    scopes = root_scope("*.log", "!keep.log")

    assert is_ignored(scopes, "x.log", is_directory=False)
    assert not is_ignored(scopes, "keep.log", is_directory=False)


def test_comments_and_blank_lines_are_ignored():
    scopes = root_scope("# a comment", "", "*.log")

    assert is_ignored(scopes, "x.log", is_directory=False)
    assert not is_ignored(scopes, "x.py", is_directory=False)


def test_nested_negation_overrides_parent_scope():
    scopes = (build_scope("", ["*.log"]), build_scope("pkg", ["!keep.log"]))

    assert is_ignored(scopes, "pkg/drop.log", is_directory=False)
    assert not is_ignored(scopes, "pkg/keep.log", is_directory=False)


def test_a_bad_line_never_stops_the_other_rules():
    scopes = root_scope("!", "a[z-a]", "*.log")

    assert is_ignored(scopes, "x.log", is_directory=False)