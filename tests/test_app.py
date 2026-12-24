"""The Studio, driven without a browser."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from engine.about import AUTHOR, EMAIL, LINKEDIN
from engine.project import model_to_inp
from engine.sample_network import create_sample_network
from networks import gravity_line

APP = str(Path(__file__).resolve().parents[1] / "app.py")


@pytest.fixture(autouse=True)
def own_settings(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setattr(sys, "argv", ["app.py"])


def open_app(monkeypatch=None, path: Path | None = None) -> AppTest:
    if path is not None:
        monkeypatch.setattr(sys, "argv", ["app.py", "--input", str(path)])
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception
    return at


def click(at: AppTest, key: str) -> AppTest:
    at.button(key=key).click().run()
    assert not at.exception
    return at


def finish(at: AppTest) -> AppTest:
    at.session_state["job"].wait(60)
    at.run()
    assert not at.exception
    return at


@pytest.mark.parametrize("lang", ["EN", "FR"])
def test_from_the_example_to_the_result(lang: str) -> None:
    at = open_app()
    at.segmented_control(key="lang_choice").set_value(lang).run()
    assert at.button(key="step_rules").disabled
    click(at, "example"), click(at, "next")
    finish(click(at, "run"))
    assert len(at.success) == 1 and len(at.metric) == 3
    assert at.session_state["job"].sized
    for tab in ("map", "pipes", "bill", "nodes", "todo"):
        at.segmented_control(key="tab").set_value(tab).run()
        assert not at.exception


def test_rules_survive_a_change_of_step() -> None:
    at = open_app()
    click(at, "example"), click(at, "next"), click(at, "preset_rural")
    at.number_input(key="n_p_min").set_value(12.0).run()
    click(at, "step_network"), click(at, "step_rules")
    assert at.number_input(key="n_p_min").value == 12.0 and at.number_input(key="n_v_max").value == 1.8


def test_a_new_network_forgets_the_old_result(tmp_path: Path, monkeypatch) -> None:
    client = tmp_path / "client.inp"
    client.write_bytes(model_to_inp(gravity_line(80.0, [("CLIENT", 0.01, 20.0)])))
    before = client.read_bytes()
    monkeypatch.setattr("engine.epanet_launcher.find_epanet_exe", lambda: None)
    at = open_app(monkeypatch, client)
    click(at, "example"), click(at, "next")
    finish(click(at, "run"))
    click(at, "step_network"), click(at, "reload")
    assert at.session_state["job"] is None and at.button(key="step_result").disabled
    click(at, "next")
    finish(click(at, "run"))
    click(at, "save_open")
    assert client.read_bytes() == before
    assert (tmp_path / "client_sized.inp").exists()


def test_fire_needs_a_hydrant() -> None:
    at = open_app()
    click(at, "example"), click(at, "next"), click(at, "preset_fire")
    assert len(at.multiselect(key="hydrants").value) == 2
    at.multiselect(key="hydrants").set_value([]).run()
    click(at, "run")
    assert at.session_state["job"] is None and any("hydrant" in m.value for m in at.markdown)


def test_impossible_rule_offers_a_way_out() -> None:
    at = open_app()
    click(at, "example"), click(at, "next")
    at.number_input(key="n_p_min").set_value(60.0).run()
    finish(click(at, "run"))
    assert at.error and at.session_state["job"].result is not None
    fix = next(b for b in at.button if b.key and b.key.startswith("fix_result"))
    finish(click(at, fix.key))
    assert at.success and not at.error


def test_unusable_file_is_explained(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "bad.inp"
    path.write_bytes(b"nothing useful")
    at = open_app(monkeypatch, path)
    assert at.error and at.button(key="step_rules").disabled
    path.write_bytes(model_to_inp(create_sample_network()))
    click(at, "reload")
    assert not at.error and not at.button(key="step_rules").disabled


def test_stop_keeps_the_page_alive() -> None:
    at = open_app()
    click(at, "example"), click(at, "next"), click(at, "run")
    at.session_state["job"].stop()
    finish(at)
    assert at.session_state["job"].result is not None or at.session_state["job"].issues


def test_author_is_on_the_page() -> None:
    signature = open_app().caption[-1].value
    assert AUTHOR in signature and f"mailto:{EMAIL}" in signature and LINKEDIN in signature
