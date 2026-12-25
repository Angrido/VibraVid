# 12.11.26

import importlib
import re

import pytest
from playwright.sync_api import expect

PAGES = ["/", "/downloads/", "/watchlist/", "/arr/", "/arr-stack/", "/arr-missing/", "/settings/", "/logs/"]


def open_more_menu_if_phone(page, device):
    if device == "mobile":
        page.get_by_role("button", name="More").click()


def assert_no_horizontal_scroll(page):
    overflow = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
    assert overflow <= 0, f"{page.url} scrolls sideways by {overflow}px"


def search_for(page, query, site_name):
    page.goto(f"/search/?query={query}&site={site_name}")


@pytest.mark.parametrize("path", PAGES)
def test_pages_render_without_errors_or_sideways_scroll(page, path):
    page.goto(path)
    expect(page.locator("h1").first).to_be_visible()
    assert_no_horizontal_scroll(page)
    assert page.errors == []


def test_navigation_reaches_every_section_and_marks_the_current_one(page, device):
    page.goto("/")
    nav = page.get_by_role("navigation", name="Sections")
    for label, heading in (("Download", "Nothing running"), ("Watchlist", "Watchlist"), ("Search", "What do you want to watch?")):
        nav.get_by_role("link", name=label, exact=True).click()
        expect(nav.get_by_role("link", name=label, exact=True)).to_have_attribute("aria-current", "page")
        expect(page.get_by_text(heading).first).to_be_visible()

    for label in ("Settings", "Logs"):
        open_more_menu_if_phone(page, device)
        nav.get_by_role("link", name=label, exact=True).click()
        expect(page.get_by_role("heading", level=1, name=label)).to_be_visible()
        expect(nav.get_by_role("link", name=label, exact=True, include_hidden=True)).to_have_attribute("aria-current", "page")
    assert page.errors == []


def test_desktop_uses_a_sidebar_and_phones_a_bottom_tab_bar(page, device):
    page.goto("/")
    box = page.get_by_role("navigation", name="Sections").get_by_role("link", name="Search").bounding_box()
    more = page.get_by_role("button", name="More")
    if device == "desktop":
        assert box["x"] < 232
        expect(more).to_be_hidden()
    else:
        assert box["y"] > 844 - 80
        expect(more).to_be_visible()


@pytest.mark.parametrize("device", ["mobile"])
def test_phone_more_menu_opens_closes_with_escape_and_returns_focus(page):
    page.goto("/")
    more = page.get_by_role("button", name="More")
    settings = page.get_by_role("link", name="Settings", exact=True)
    expect(settings).to_be_hidden()
    more.click()
    expect(more).to_have_attribute("aria-expanded", "true")
    expect(settings).to_be_visible()
    page.keyboard.press("Escape")
    expect(settings).to_be_hidden()
    expect(more).to_be_focused()


@pytest.mark.parametrize("device", ["mobile"])
def test_touch_targets_are_at_least_44px_on_phones(page, site_name):
    search_for(page, "harbor", site_name)
    targets = page.locator(".cn-menu > a, .cn-menu-more, .cn-pick .cn-mini, .cn-opt:visible")
    for index in range(targets.count()):
        height = targets.nth(index).bounding_box()["height"]
        assert height >= 44, f"{targets.nth(index).inner_text()!r} is {height}px tall"


def test_search_shows_results_with_visible_actions_and_filters_by_kind(page, site_name):
    page.goto("/")
    page.get_by_label("What do you want to watch?").fill("harbor")
    page.get_by_role("search").get_by_role("button", name="Search").click()

    tiles = page.locator("#cn-results .cn-tile")
    expect(tiles).to_have_count(3)
    expect(page.get_by_role("heading", level=1)).to_have_text("harbor")
    expect(tiles.first.get_by_role("button", name="Download")).to_be_visible()
    expect(tiles.nth(1).get_by_role("button", name="Episodes")).to_be_visible()
    expect(tiles.first.get_by_role("button", name="Add to watchlist")).to_be_visible()

    page.locator("#cn-kinds").get_by_role("button", name="Movies").click()
    expect(page.locator("#cn-results .cn-tile:visible")).to_have_count(1)
    expect(page.locator("#cn-count")).to_have_text("1")
    assert_no_horizontal_scroll(page)
    assert page.errors == []


def test_quality_options_stay_folded_until_asked(page, site_name):
    search_for(page, "harbor", site_name)
    tile = page.locator("#cn-results .cn-tile").first
    quality = tile.get_by_label("Video quality")
    expect(quality).to_be_hidden()
    tile.get_by_text("Quality and tracks").click()
    expect(quality).to_be_visible()


def test_series_page_counts_selected_episodes_and_shows_the_season_tray(page, site_name):
    search_for(page, "orchard", site_name)
    page.locator("#cn-results .cn-tile").nth(1).get_by_role("button", name="Episodes").click()

    expect(page.get_by_role("heading", level=1, name="Glass Orchard")).to_be_visible()
    expect(page.locator("#cn-seasons-list").get_by_role("button")).to_have_count(2)
    episodes = page.locator('.cn-spanel[data-season="1"] .cn-ep')
    episodes.nth(0).click()
    episodes.nth(1).click()
    expect(page.locator("#cn-go-1")).to_have_text("Download 2 episodes")

    page.get_by_role("button", name=re.compile("Season 2")).click()
    expect(page.locator('.cn-spanel[data-season="2"]')).to_be_visible()
    page.get_by_role("checkbox", name="Select season 2 for a batch download").check()
    expect(page.locator("#cn-tray")).to_have_class(re.compile("is-show"))
    expect(page.locator("#cn-tray-txt")).to_contain_text("1 season selected")
    assert_no_horizontal_scroll(page)
    assert page.errors == []


def open_series(page, site_name):
    search_for(page, "orchard", site_name)
    page.locator("#cn-results .cn-tile").nth(1).get_by_role("button", name="Episodes").click()
    expect(page.get_by_role("heading", level=1, name="Glass Orchard")).to_be_visible()


def test_reloading_the_series_page_does_not_resubmit_the_search_form(page, site_name):
    open_series(page, site_name)
    assert re.search(r"/series-detail/\?page=[\w-]+$", page.url)
    sent = []
    page.on("request", lambda request: sent.append(request.method) if "/series-detail/" in request.url else None)

    page.reload()

    expect(page.get_by_role("heading", level=1, name="Glass Orchard")).to_be_visible()
    assert sent == ["GET"]
    assert page.errors == []


def test_an_expired_series_page_returns_to_search_and_says_why(page):
    page.goto("/series-detail/?page=expired")

    expect(page.get_by_text("This page has expired. Open the title again from the search results.")).to_be_visible()


def record_downloads(page, qualities=None):
    """Answer download form posts and the quality check here; return what the page sent."""
    seen = {"downloads": 0, "quality_checks": 0}

    def handle(route):
        request = route.request
        if request.method == "POST" and "/api/available-qualities/" in request.url:
            seen["quality_checks"] += 1
            if qualities is None:
                route.fulfill(status=503, json={"message": "Provider unavailable right now."})
            else:
                route.fulfill(json={"qualities": qualities})
            return
        if request.method == "POST" and "download_type=" in (request.post_data or ""):
            seen["downloads"] += 1
            route.fulfill(content_type="text/html", body="<!doctype html><title>queued</title><h1>Queued</h1>")
            return
        route.fallback()

    page.route("**/*", handle)
    return seen


def test_default_download_skips_the_quality_check(page, site_name):
    open_series(page, site_name)
    seen = record_downloads(page)
    page.locator('.cn-spanel[data-season="1"]').get_by_role("button", name="Whole season").click()
    expect(page.get_by_role("heading", level=1, name="Queued")).to_be_visible()
    assert seen == {"downloads": 1, "quality_checks": 0}


def test_failed_quality_check_explains_itself_next_to_the_button(page, site_name):
    open_series(page, site_name)
    seen = record_downloads(page)
    page.locator("#cn-series-quality select").select_option("1080p")
    whole = page.locator('.cn-spanel[data-season="1"]').get_by_role("button", name="Whole season")
    whole.click()
    note = page.locator('.cn-spanel[data-season="1"] .cn-msg.is-near')
    expect(note).to_have_text("Provider unavailable right now.")
    expect(whole).to_be_enabled()
    expect(whole).to_have_text("Whole season")  # the label (and any icon) is kept while checking
    assert seen["downloads"] == 0 and seen["quality_checks"] >= 1


def test_download_selected_waits_for_a_selection(page, site_name):
    open_series(page, site_name)
    go = page.locator("#cn-go-1")
    expect(go).to_be_disabled()
    expect(page.locator("#cn-go-note-1")).to_be_visible()
    page.locator('.cn-spanel[data-season="1"] .cn-ep').first.click()
    expect(go).to_be_enabled()
    expect(page.locator("#cn-go-note-1")).to_be_hidden()


def test_hidden_season_tray_is_out_of_the_tab_order(page, site_name):
    open_series(page, site_name)
    tray = page.locator("#cn-tray")
    expect(tray).to_have_attribute("inert", "")
    pick = page.get_by_role("checkbox", name="Select season 1 for a batch download")
    pick.check()
    expect(tray).not_to_have_attribute("inert", "")
    expect(page.locator("#cn-tray-txt")).to_have_attribute("role", "status")
    pick.uncheck()
    expect(tray).to_have_attribute("inert", "")


@pytest.mark.parametrize("device", ["desktop"])
def test_schedule_picker_keeps_focus_and_centres_its_toast(page, site_name):
    open_series(page, site_name)
    page.route("**/schedule/add/", lambda route: route.fulfill(json={"success": True}))
    dots = page.locator('.cn-spanel[data-season="1"] .cn-season-hd').get_by_role("button", name="More options")
    dots.click()
    page.get_by_role("menuitem", name="Schedule…").click()
    dialog = page.get_by_role("dialog")
    expect(dialog).to_be_visible()

    day = dialog.locator(".cn-sch-days .cn-sch-cell").nth(3)
    day.focus()
    page.keyboard.press("Enter")
    expect(day).to_have_attribute("aria-pressed", "true")
    expect(day).to_be_focused()

    box = dialog.bounding_box()  # a click on the sheet's own padding must not close it
    page.mouse.click(box["x"] + 4, box["y"] + box["height"] / 2)
    expect(dialog).to_be_visible()

    dialog.get_by_role("button", name="Schedule", exact=True).click()
    expect(dialog).to_be_hidden()
    expect(dots).to_be_focused()
    toast = page.locator(".cn-sch-toast")
    expect(toast).to_contain_text("Scheduled for")
    page.wait_for_timeout(400)  # let cn-rise finish: the toast must stay centred afterwards
    toast_box = toast.bounding_box()
    centre = toast_box["x"] + toast_box["width"] / 2
    assert abs(centre - 1440 / 2) <= 2, centre


def test_stop_all_asks_first_and_returns_focus(page, active_download):
    stops = []
    page.route("**/api/stop-all-downloads/", lambda route: (stops.append(1), route.fulfill(json={"status": "success"})))
    page.goto("/downloads/")
    stop_all = page.get_by_role("button", name="Stop all downloads")
    stop_all.click()
    dialog = page.get_by_role("dialog", name="Stop all downloads?")
    expect(dialog).to_be_visible()
    expect(dialog.get_by_role("button", name="Cancel")).to_be_focused()
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    expect(stop_all).to_be_focused()
    assert stops == []

    stop_all.click()
    page.get_by_role("dialog").get_by_role("button", name="Stop all").click()
    expect(page.get_by_role("dialog")).to_be_hidden()
    for _ in range(30):
        if stops:
            break
        page.wait_for_timeout(100)
    assert stops == [1]


def test_running_downloads_list_is_not_a_live_region(page, active_download):
    page.goto("/downloads/")
    expect(page.locator("#cn-reel-active .cn-ln")).to_have_count(1)
    expect(page.locator("#cn-reel-active")).not_to_have_attribute("aria-live", re.compile(".*"))
    expect(page.locator("#cn-dl-announce")).to_have_attribute("role", "status")


def test_downloads_page_shows_the_running_download_live(page, active_download):
    page.goto("/downloads/")
    expect(page.locator("#cn-hero-title")).to_have_text("Night Harbor")
    expect(page.locator("#cn-hero-pct")).to_contain_text("42")
    expect(page.get_by_role("progressbar")).to_have_attribute("aria-valuenow", "42")
    expect(page.locator("#cn-hero-stop")).to_be_visible()
    expect(page.locator("#cn-reel-active .cn-ln")).to_have_count(1)
    expect(page.locator("#cn-nav-active")).to_have_text("1")
    assert page.errors == []


def test_progress_fills_slide_with_transform_instead_of_width(page, active_download):
    # Design contract: only transform/opacity animate. The fill stays full width and slides to --p.
    page.goto("/downloads/")
    expect(page.get_by_role("progressbar")).to_have_attribute("aria-valuenow", "42")
    page.wait_for_timeout(600)  # let the 420ms transform transition settle
    for selector in ("#cn-hero-bar", "#cn-reel-active .cn-ln-bar i"):
        fill = page.locator(selector).first
        bar = fill.evaluate("""node => {
            const style = getComputedStyle(node);
            return {inline: node.style.width, p: node.style.getPropertyValue("--p").trim(),
                    transition: style.transitionProperty, matrix: new DOMMatrix(style.transform).m41,
                    fill: node.offsetWidth, track: node.parentElement.clientWidth};
        }""")
        assert bar["inline"] == "" and bar["p"] == "42%", bar
        assert "width" not in bar["transition"], bar
        assert bar["fill"] == bar["track"], bar
        assert abs(bar["matrix"] - (0.42 - 1) * bar["track"]) < 1, bar


def test_downloads_page_explains_an_empty_queue(page):
    page.goto("/downloads/")
    expect(page.get_by_role("heading", name="Nothing running")).to_contain_text("Queue is empty")
    expect(page.locator("#cn-h-now")).to_be_hidden()
    expect(page.locator("#cn-h-queue")).to_be_hidden()
    expect(page.locator("#cn-nav-active")).to_be_hidden()
    expect(page.locator(".cn-skel")).to_have_count(0)


def test_recent_results_keep_poster_and_track_details_inside_their_tile(page, download_history):
    page.goto("/downloads/")
    tiles = page.locator("#cn-reel-hist .cn-tile")
    expect(tiles).to_have_count(2)
    expect(tiles.last.get_by_role("button", name="Retry")).to_be_visible()
    spills = tiles.evaluate_all("""tiles => tiles.flatMap(tile => {
        const edge = tile.getBoundingClientRect().right;
        return [...tile.querySelectorAll("*")].filter(node => node.getBoundingClientRect().right > edge + 1)
            .map(node => node.getAttribute("class") + " ends at " + Math.round(node.getBoundingClientRect().right - edge) + "px");
    })""")
    assert spills == [], spills


def test_watchlist_empty_state_points_to_search(page):
    page.goto("/watchlist/")
    expect(page.get_by_text("Nothing on your watchlist yet")).to_be_visible()
    page.get_by_role("link", name="Find something to watch").click()
    expect(page).to_have_url(re.compile(r"/$"))


def test_settings_tabs_follow_keyboard_and_deep_links(page):
    page.goto("/settings/#arr")
    expect(page.get_by_role("tab", name="ARR")).to_have_attribute("aria-selected", "true")
    expect(page.get_by_role("tabpanel", name="ARR")).to_be_visible()

    page.get_by_role("tab", name="ARR").focus()
    page.keyboard.press("ArrowRight")
    expect(page.get_by_role("tab", name="Extensions")).to_be_focused()
    expect(page.get_by_role("tabpanel", name="Extensions")).to_be_visible()
    expect(page).to_have_url(re.compile("#plug$"))


def test_logs_list_rows_are_keyboard_buttons(page):
    page.goto("/logs/")
    expect(page.locator("#cn-logs-list-logs")).not_to_have_attribute("aria-busy", "true")
    rows = page.locator("#cn-logs-list-logs button.cn-ln")
    if rows.count():
        rows.first.focus()
        page.keyboard.press("Enter")
        expect(rows.first).to_have_attribute("aria-current", "true")
    else:
        expect(page.locator("#cn-logs-list-logs")).to_contain_text("No log files found.")


def test_login_hides_the_app_until_signed_in(page, monkeypatch):
    monkeypatch.setenv("VIBRAVID_USERNAME", "admin")
    monkeypatch.setenv("VIBRAVID_PASSWORD", "s3cret")
    page.goto("/watchlist/")
    expect(page.get_by_role("heading", name="Sign in")).to_be_visible()

    page.get_by_label("Username").fill("admin")
    page.get_by_label("Password", exact=True).fill("wrong")
    page.get_by_role("button", name="Show password").click()
    expect(page.get_by_label("Password", exact=True)).to_have_attribute("type", "text")
    page.get_by_role("button", name="Sign in").click()
    expect(page.get_by_role("alert")).to_be_visible()

    page.get_by_label("Password", exact=True).fill("s3cret")
    page.get_by_role("button", name="Sign in").click()
    expect(page.get_by_role("heading", level=1, name="Watchlist")).to_be_visible()
    assert_no_horizontal_scroll(page)


@pytest.mark.parametrize("device", ["desktop"])
def test_expired_session_sends_page_scripts_to_the_login_page(page, monkeypatch):
    monkeypatch.setenv("VIBRAVID_USERNAME", "admin")
    monkeypatch.setenv("VIBRAVID_PASSWORD", "s3cret")
    page.goto("/downloads/")
    page.get_by_label("Username").fill("admin")
    page.get_by_label("Password", exact=True).fill("s3cret")
    page.get_by_role("button", name="Sign in").click()
    expect(page.locator("#cn-reel-active")).not_to_have_attribute("aria-busy", "true")

    page.context.clear_cookies()  # the session expires while the page keeps polling
    expect(page).to_have_url(re.compile(r"/login/\?next=%2Fdownloads%2F$"), timeout=10000)
    expect(page.get_by_role("heading", name="Sign in")).to_be_visible()


def test_reduced_motion_turns_animations_off(open_context, device):
    page = open_context(device, reduced_motion="reduce").new_page()
    page.goto("/watchlist/")
    duration = page.locator(".cn-page-hd").evaluate("node => parseFloat(getComputedStyle(node).animationDuration)")
    assert duration < 0.01


def test_italian_interface_translates_the_new_shell(open_context, live_url, device):
    context = open_context(device)
    context.add_cookies([{"name": "vv_lang", "value": "it", "url": live_url}])
    page = context.new_page()
    page.goto("/")
    expect(page.get_by_text("Cosa vuoi guardare?")).to_be_visible()
    expect(page.get_by_role("navigation", name="Sezioni")).to_be_visible()
    if device == "mobile":
        expect(page.get_by_role("button", name="Altro")).to_be_visible()


def test_link_buttons_keep_the_button_text_colour(page):
    page.goto("/arr/")
    colours = page.locator("a.cn-cta").first.evaluate("""link => {
        const button = document.createElement("button");
        button.className = link.className;
        link.after(button);
        return [getComputedStyle(link).color, getComputedStyle(button).color];
    }""")
    assert colours[0] == colours[1]


def test_search_heading_does_not_touch_the_search_field(page):
    page.goto("/")
    heading = page.get_by_role("heading", level=1).bounding_box()
    field = page.locator(".cn-seek").bounding_box()
    assert field["y"] - (heading["y"] + heading["height"]) >= 12


def test_tool_status_stays_inside_the_binaries_list(page):
    page.route("**/api/dependencies/", lambda route: route.fulfill(json={"dependencies": [
        {"name": "Velora", "version": "2.2.0", "path": "/home/someone/" + "very-long-folder/" * 12, "required": True, "found": True},
    ]}))
    page.goto("/settings/#plug")
    badge = page.locator("#cn-deps .cn-st")
    expect(badge).to_be_visible()
    inner, outer = badge.bounding_box(), page.locator("#cn-deps").bounding_box()
    assert inner["x"] + inner["width"] <= outer["x"] + outer["width"]


def test_missing_tools_are_installed_with_one_click(page):
    installed = set()

    def install(route):
        name = route.request.post_data_json["name"]
        if name == "mkvmerge":
            route.fulfill(json={"success": False, "command": "sudo apt install mkvtoolnix"})
            return
        installed.add(name)
        if name == "yt-dlp":
            route.abort()
            return
        route.fulfill(json={"success": True})

    page.route("**/api/dependencies/", lambda route: route.fulfill(json={"dependencies": [
        {"name": name, "version": "", "path": f"/tools/{name}" if name in installed else None, "required": name == "mkvmerge",
         "found": name in installed}
        for name in ("mkvmerge", "yt-dlp", "deno")
    ]}))
    page.route("**/api/dependencies/install/", install)
    page.goto("/settings/#plug")

    page.get_by_role("button", name="Install deno").click()
    expect(page.locator("#cn-binaries-msg")).to_have_text("Installed: deno.")
    expect(page.get_by_role("button", name="Install deno")).to_have_count(0)

    page.get_by_role("button", name="Install missing tools").click()
    expect(page.locator("#cn-binaries-msg")).to_contain_text("Could not install: mkvmerge. Details")
    expect(page.locator("#cn-binaries-msg")).to_contain_text("sudo apt install mkvtoolnix")
    assert installed == {"deno", "yt-dlp"}
    expect(page.get_by_role("button", name="Install mkvmerge")).to_be_enabled()


def test_season_checkbox_sits_beside_its_button_and_batch_download_asks_first(page, site_name):
    open_series(page, site_name)
    assert page.locator("button input").count() == 0
    page.get_by_role("checkbox", name="Select season 2 for a batch download").check()
    expect(page.locator('.cn-spanel[data-season="1"]')).to_be_visible()
    page.locator("#cn-seasons-btn").click()
    dialog = page.get_by_role("dialog")
    expect(dialog).to_contain_text("Download seasons 2?")
    dialog.get_by_role("button", name="Cancel").click()
    expect(dialog).to_have_count(0)
    expect(page.locator("#cn-seasons-input")).to_have_value("")


def test_download_all_is_posted_only_after_the_confirmation(page, site_name):
    open_series(page, site_name)
    posted = []
    page.route("**/series-detail/**", lambda route: (posted.append(route.request.post_data), route.fulfill(body="ok"))
               if route.request.method == "POST" else route.continue_())
    page.locator("#cn-all").click()
    expect(page.get_by_role("dialog")).to_be_visible()
    assert posted == []
    page.get_by_role("dialog").get_by_role("button", name="Download all").click()
    page.wait_for_function("document.body.textContent.trim() === 'ok'")
    assert len(posted) == 1 and "full_series" in posted[0]


def test_idle_downloads_page_counts_what_is_still_queued(page, monkeypatch):
    dashboard = importlib.import_module("searchapp.views.dashboard")
    queued = [{"id": f"q-{n}", "title": f"Queued {n}", "site": "raiplay"} for n in range(3)]
    monkeypatch.setattr(dashboard, "_get_scheduled_downloads", lambda exclude_ids=None: [dict(item) for item in queued])
    page.goto("/downloads/")
    expect(page.get_by_role("heading", name="Nothing running")).to_contain_text("3 waiting in the queue")
    expect(page.locator("#cn-reel-queue .cn-sub").first).to_have_text("RaiPlay")


def test_changing_scope_keeps_the_searched_title(page, site_name):
    search_for(page, "harbor lights", site_name)
    page.get_by_role("link", name="Change scope").click()
    expect(page.get_by_role("searchbox")).to_have_value("harbor lights")


def test_result_cards_line_up_their_buttons_and_offer_the_watchlist_on_the_poster(page, site_name):
    search_for(page, "a", site_name)
    tiles = page.locator("#cn-results .cn-tile")
    expect(tiles.locator(".cn-poster").get_by_role("button", name="Add to watchlist")).to_have_count(3)
    bottoms = tiles.evaluate_all("""tiles => {
        return tiles.filter(tile => tile.offsetTop === tiles[0].offsetTop).map(tile => {
            const buttons = tile.querySelector(".cn-pick");
            return buttons.offsetTop + buttons.offsetHeight;
        });
    }""")
    assert len(bottoms) > 1 and len(set(bottoms)) == 1, bottoms


def test_library_sections_link_to_each_other(page):
    page.goto("/arr/")
    for name, path in (("Missing from library", "/arr-missing/"), ("ARR Queue", "/arr-stack/"), ("Library", "/arr/")):
        sections = page.get_by_role("navigation", name="Library sections")
        sections.get_by_role("link", name=name, exact=True).click()
        expect(page).to_have_url(re.compile(re.escape(path) + "$"))
        expect(sections.get_by_role("link", name=name, exact=True)).to_have_attribute("aria-current", "page")


@pytest.fixture
def watched_title(live_url, monkeypatch):
    monkeypatch.setenv("DJANGO_ALLOW_ASYNC_UNSAFE", "true")
    models = importlib.import_module("searchapp.models")
    item = models.WatchlistItem.objects.create(
        name="Glass Orchard", source_alias="streamingcommunity", item_payload="{}", num_seasons=2
    )
    yield item
    item.delete()


def test_watchlist_saves_a_change_without_a_save_button(page, watched_title):
    page.goto("/watchlist/")
    seasons = page.get_by_label("Seasons to monitor")
    expect(seasons).to_be_hidden()
    page.get_by_role("switch", name="Automatic downloads").click()
    expect(page.locator(".cn-quality-result")).to_have_text("Saved")
    expect(seasons).to_be_visible()
    seasons.select_option("2")
    expect(page.locator(".cn-quality-result")).to_have_text("Saved")
    page.reload()
    expect(page.get_by_role("switch", name="Automatic downloads")).to_be_checked()
    expect(page.get_by_label("Seasons to monitor")).to_have_value("2")


def test_failed_watchlist_save_puts_the_saved_choice_back(page, watched_title):
    page.route("**/watchlist/auto/**", lambda route: route.abort())
    page.goto("/watchlist/")
    switch = page.get_by_role("switch", name="Automatic downloads")
    switch.click()
    expect(page.locator(".cn-sch-toast")).to_be_visible()
    expect(switch).not_to_be_checked()


@pytest.fixture
def failed_arr_request(live_url, monkeypatch):
    monkeypatch.setenv("DJANGO_ALLOW_ASYNC_UNSAFE", "true")
    models = importlib.import_module("searchapp.models")
    request = models.ArrMediaRequest.objects.create(
        arr_id=4, arr_source="sonarr", title="Paper Comets", content_type="serie",
        status="failed", last_error="search_no_results", season_number=1, episode_number=2,
    )
    models.ArrProcessingQueue.objects.create(dedup_key="sonarr_4_s1_e2", media_request=request)
    yield request
    request.delete()


def test_queue_row_actions_are_reachable_without_sideways_scroll(page, failed_arr_request):
    page.goto("/arr-stack/")
    for name in ("Retry", "Delete"):
        box = page.get_by_role("button", name=name).bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= page.viewport_size["width"], (name, box)


def test_quality_check_on_a_card_uses_the_download_form(page, site_name):
    search_for(page, "a", site_name)
    card = page.locator("#cn-results .cn-tile[data-is-movie=true]").first
    card.locator(".cn-pick form").evaluate("""form => {
        const audio = document.createElement("input");
        Object.assign(audio, {type: "hidden", name: "audio_language", value: "jpn"});
        form.append(audio);
    }""")
    card.locator("summary").click()
    with page.expect_request("**/available-qualities/") as sent:
        card.locator(".cn-quality-check").click()
    assert "jpn" in sent.value.post_data


def test_selected_section_stays_highlighted_under_the_pointer(page):
    page.goto("/arr/")
    current = page.get_by_role("navigation", name="Library sections").locator("[aria-current=page]")
    before = current.evaluate("link => getComputedStyle(link).backgroundColor")
    current.hover()
    page.wait_for_timeout(400)
    assert current.evaluate("link => getComputedStyle(link).backgroundColor") == before
