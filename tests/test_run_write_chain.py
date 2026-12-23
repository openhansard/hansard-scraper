import pytest

from exceptions import HansardWriteCheckError
from scripts import run_write_chain
from scripts.run_write_chain import run_write_chain as run_chain

_WRITE = "scripts.apply_speaker_links write-chain/plan.json"
_FOLLOW_ONS = (
    "scripts.apply_report_askers --report-id 1 2; "
    "scripts.apply_report_participants --report-id 1 2"
)


@pytest.fixture
def run_log(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, bool]]:
    run_log: list[tuple[str, bool]] = []
    monkeypatch.setattr(
        run_write_chain,
        "refresh_report_search_views",
        lambda session: run_log.append(("refresh report search views", True)),
    )
    monkeypatch.setattr(
        run_write_chain,
        "empty_report_search_masks",
        lambda session: run_log.append(("empty report search masks", True)),
    )
    monkeypatch.setattr(
        run_write_chain,
        "_run_write_command",
        lambda tokens, is_commit: run_log.append((" ".join(tokens), is_commit)),
    )
    monkeypatch.setattr(run_write_chain, "validate_can_write", lambda url: None)
    monkeypatch.setattr(run_write_chain, "_validate_no_refresh_running", lambda: None)
    return run_log


def test_a_dry_run_runs_only_the_write_without_commit(
    run_log: list[tuple[str, bool]],
) -> None:
    run_chain(_WRITE, _FOLLOW_ONS, is_commit=False)

    assert run_log == [(_WRITE, False)]


def test_a_commit_empties_the_masks_then_runs_the_write_then_each_follow_on_dry_before_commit_then_refreshes_the_search_views(
    run_log: list[tuple[str, bool]],
) -> None:
    run_chain(_WRITE, _FOLLOW_ONS, is_commit=True)

    assert run_log == [
        ("empty report search masks", True),
        (_WRITE, True),
        ("scripts.apply_report_askers --report-id 1 2", False),
        ("scripts.apply_report_askers --report-id 1 2", True),
        ("scripts.apply_report_participants --report-id 1 2", False),
        ("scripts.apply_report_participants --report-id 1 2", True),
        ("refresh report search views", True),
    ]


def test_a_refresh_still_running_stops_the_chain_before_any_write(
    run_log: list[tuple[str, bool]], monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse() -> None:
        raise HansardWriteCheckError("1 refresh run is still RUNNING")

    monkeypatch.setattr(run_write_chain, "_validate_no_refresh_running", refuse)

    with pytest.raises(HansardWriteCheckError):
        run_chain(_WRITE, _FOLLOW_ONS, is_commit=True)

    assert run_log == []


def test_a_failed_write_stops_the_chain_before_its_follow_ons(
    run_log: list[tuple[str, bool]], monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_on_the_write(tokens: list[str], is_commit: bool) -> None:
        run_log.append((tokens[0], is_commit))
        raise HansardWriteCheckError("exited with 1")

    monkeypatch.setattr(run_write_chain, "_run_write_command", fail_on_the_write)

    with pytest.raises(HansardWriteCheckError):
        run_chain(_WRITE, _FOLLOW_ONS, is_commit=True)

    assert run_log == [
        ("empty report search masks", True),
        ("scripts.apply_speaker_links", True),
    ]


@pytest.mark.parametrize(
    "command",
    [
        pytest.param("scripts.refresh_x", id="not an apply_ module"),
        pytest.param("refresh", id="not a scripts module"),
        pytest.param("scripts.apply_no_such_script", id="no such script"),
        pytest.param(
            "scripts.apply_speaker_links x --commit", id="commit passed by hand"
        ),
        pytest.param("", id="empty"),
        pytest.param("scripts.apply_speaker_links; rm -rf /", id="shell text"),
    ],
)
def test_a_command_outside_the_apply_scripts_is_refused(
    command: str, run_log: list[tuple[str, bool]]
) -> None:
    with pytest.raises(HansardWriteCheckError):
        run_chain(command, "", is_commit=True)

    assert run_log == []


def test_a_follow_on_outside_the_apply_scripts_is_refused_before_the_write(
    run_log: list[tuple[str, bool]],
) -> None:
    with pytest.raises(HansardWriteCheckError):
        run_chain(_WRITE, "scripts.refresh_x", is_commit=True)

    assert run_log == []
