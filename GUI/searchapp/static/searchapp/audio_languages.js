(function () {
    "use strict";
    const node = document.getElementById("cn-audio-config");
    if (!node) return;
    const config = JSON.parse(node.textContent || "{}");
    const languages = config.languages || [];
    const allowed = new Set(["auto", "all", ...languages.map(language => language.code)]);
    const dialog = document.getElementById("cn-track-dialog");
    const confirmed = new WeakSet();
    let movieForm = null;
    let movieSubmitter = null;
    let tracks = [];
    let checking = false;
    let checkedChoice = "auto";
    let audioSummary = "";
    let trackSummary = "";
    let selected = config.selection || "auto";
    if (!allowed.has(selected)) selected = "auto";

    function codes(value) {
        return String(value || "").toLowerCase().split(/[,|\s/]+/).filter(Boolean);
    }
    function describeAudio(select) {
        const description = select.closest(".cn-audio-picker")?.querySelector(".cn-audio-description");
        if (!description) return;
        description.textContent = select.value === "auto"
            ? "Automatic uses configured preferences or the source's original audio; it does not guarantee a specific language."
            : select.value === "all"
                ? (languages.length
                    ? "Downloads the available audio tracks among your configured languages. This does not include every language offered by the source."
                    : "Downloads all available selectable audio tracks. Combined files retain their original audio.")
                : "Downloads audio in the selected language. If it is unavailable or cannot be verified, the download stops. For combined files, use Automatic.";
    }
    function matches(available, wanted) {
        return available === wanted || (!wanted.includes("-") && available.split("-")[0] === wanted);
    }
    function availableForSelection(available, choice) {
        if (choice === "auto") return true;
        const wanted = choice === "all" ? languages.map(language => language.code.toLowerCase()) : [choice.toLowerCase()];
        return (available || []).some(language => !wanted.length || wanted.some(code => matches(language.code.toLowerCase(), code)));
    }
    function eligible(element) {
        if (selected === "auto") return true;
        const available = codes(element.dataset.verifiedLanguages || element.dataset.languages);
        if (!available.length) return true;
        const wanted = selected === "all" ? languages.map(language => language.code.toLowerCase()) : [selected.toLowerCase()];
        return !wanted.length || wanted.some(language => available.some(code => matches(code, language)));
    }
    function qualityPickerFor(form) {
        return (form?.closest(".cn-tile") || document.getElementById("cn-series-quality"))?.querySelector(".cn-quality-picker");
    }
    function refreshDialog(error) {
        const manual = dialog.querySelector("[data-track-toggle]").checked;
        const select = dialog.querySelector("select");
        const status = dialog.querySelector(".cn-audio-result");
        select.disabled = checking;
        select.closest("label").hidden = manual;
        dialog.querySelector(".cn-audio-description").hidden = manual;
        dialog.querySelector("#cn-track-groups").hidden = !manual || !tracks.length;
        dialog.querySelector("[data-audio-download]").disabled = checking || (!manual && !!select.selectedOptions[0]?.disabled);
        status.classList.toggle("is-error", !!error);
        status.textContent = error || (checking ? "Checking the available tracks..." : manual ? trackSummary : audioSummary);
        if (error) status.scrollIntoView({block: "nearest"});
    }
    function renderTracks() {
        const groups = [["video", "Video"], ["audio", "Audio"], ["subtitle", "Subtitles"]].map(([type, title]) => {
            const offered = tracks.filter(track => track.type === type);
            if (!offered.length) return null;
            const group = document.createElement("fieldset");
            group.className = "cn-track-group";
            const legend = document.createElement("legend");
            legend.textContent = title;
            const rows = offered.map(track => window.CN.trackRow(track, type === "video" ? "radio" : "checkbox", false));
            const captions = rows.map(row => row.textContent);
            rows.forEach((row, index) => {
                if (offered[index].name && captions.filter(caption => caption === captions[index]).length > 1)
                    row.querySelector("span").append(" · " + offered[index].name);
            });
            if (type === "video") {
                rows.push(window.CN.trackRow({index: -1, type, resolution: "No video"}, "radio", false));
                const inputs = rows.map(row => row.querySelector("input"));
                const preferred = inputs.find(input => input.checked) || inputs.at(-1);
                inputs.forEach(input => { input.name = "cn-track-video"; });
                preferred.checked = true;
            }
            group.append(legend, ...rows);
            return group;
        });
        dialog.querySelector("#cn-track-groups").replaceChildren(...groups.filter(Boolean));
    }
    function reportError(qualityPicker, message) {
        if (!pickerFor(qualityPicker)) return;
        checking = false;
        audioSummary = "";
        if (!tracks.length) trackSummary = "The tracks could not be read: you will choose them on the Downloads page.";
        refreshDialog(message);
    }
    function pickerFor(qualityPicker) {
        return dialog?.open && movieForm?.closest(".cn-tile") === qualityPicker.closest(".cn-tile")
            ? dialog.querySelector(".cn-audio-picker") : null;
    }
    function selectionFor(form) {
        if (!form?.elements.namedItem("item_payload")) return null;
        const tile = form.closest(".cn-tile");
        if (tile ? !["movie", "series", "anime"].includes(tile.dataset.mediaKind)
                 : !document.getElementById("cn-series-quality")) return null;
        return form.hasAttribute("data-audio-prompt") ? form.elements.namedItem("audio_language")?.value || selected : selected;
    }
    function field(form, name, value) {
        let input = form.elements.namedItem(name);
        if (!input) {
            input = document.createElement("input"); input.type = "hidden"; input.name = name; form.appendChild(input);
        }
        input.value = value;
    }
    function prepareForm(form) {
        if (!(form instanceof HTMLFormElement)) return;
        const choice = selectionFor(form);
        if (!choice) return;
        field(form, "audio_language", choice);
        const input = form.elements.namedItem("item_payload");
        if (input) {
            try {
                const payload = JSON.parse(input.value);
                payload._audio_language = choice;
                input.value = JSON.stringify(payload);
            } catch (_) {}
        }
    }
    function applyFilter() {
        document.querySelectorAll("[data-audio-language]").forEach(button => {
            button.setAttribute("aria-pressed", String(button.dataset.audioLanguage === selected));
        });
        document.querySelectorAll('form input[name="audio_language"]').forEach(input => {
            if (!input.form.elements.namedItem("item_payload")) input.value = selected;
        });
        let shown = 0;
        const kind = document.querySelector('#cn-kinds [aria-pressed="true"]')?.dataset.kind;
        document.querySelectorAll("#cn-results .cn-tile").forEach(tile => {
            tile.hidden = !!((kind && tile.dataset.kind !== kind) || !eligible(tile));
            if (!tile.hidden) shown++;
        });
        const count = document.getElementById("cn-count");
        if (count) count.textContent = shown;
        const empty = document.getElementById("cn-nokind");
        if (empty) empty.hidden = shown > 0;

        let episodeCount = 0;
        document.querySelectorAll(".cn-spanel").forEach(panel => {
            let count = 0;
            panel.querySelectorAll(".cn-ep").forEach(episode => {
                const show = eligible(episode);
                episode.hidden = !show;
                const checkbox = episode.querySelector(".cn-ep-pick");
                if (checkbox) { checkbox.disabled = !show; if (!show) checkbox.checked = false; }
                if (show) count++;
            });
            episodeCount += count;
            const number = panel.dataset.season;
            document.querySelectorAll("[data-language-count]").forEach(label => {
                if (label.dataset.languageCount === number) label.textContent = count;
            });
            const tab = [...document.querySelectorAll(".cn-stab")].find(tab => tab.dataset.season === number);
            if (tab) {
                tab.hidden = count === 0;
                const checkbox = tab.querySelector(".cn-season-pick");
                if (checkbox) { checkbox.disabled = !count; if (!count) checkbox.checked = false; }
            }
            panel.querySelectorAll('button[type="submit"]').forEach(button => { button.disabled = !count; });
        });
        const noEpisodes = document.querySelector(".cn-language-empty");
        if (noEpisodes) noEpisodes.hidden = episodeCount > 0;
        const all = document.getElementById("cn-all");
        if (all) all.disabled = !episodeCount;
        document.dispatchEvent(new CustomEvent("cn:audio-filter"));
    }
    function setFilter(value) {
        if (!allowed.has(value)) return;
        selected = value;
        document.querySelectorAll('[data-audio-prompt] input[name="audio_language"]').forEach(input => { input.value = value; });
        document.querySelectorAll(".cn-quality-picker").forEach(picker => {
            picker.dispatchEvent(new CustomEvent("cn:audio-change", {bubbles: true}));
        });
        applyFilter();
    }
    function applyAvailable(qualityPicker, result) {
        const picker = pickerFor(qualityPicker);
        if (!picker) return;
        const select = picker.querySelector("select");
        checking = false;
        tracks = result.tracks || [];
        trackSummary = !tracks.length
            ? "This provider shows its tracks when the download starts: you will choose them on the Downloads page."
            : movieForm.matches("[data-audio-prompt]")
                ? "Only the tracks you tick are downloaded."
                : window.t("Tracks of {sample}. The other episodes get the same choice; if the video or audio is missing, the Downloads page asks you.").replace("{sample}", result.sample);
        renderTracks();
        if (!result.audio_supported) {
            audioSummary = "Automatic uses configured preferences or the source's original audio. Explicit languages are checked when tracks are prepared and may be unverifiable.";
            refreshDialog();
            return;
        }
        const available = (result.audio_languages || []).filter(language => !languages.length ||
            languages.some(configured => matches(language.code.toLowerCase(), configured.code.toLowerCase())));
        if (!languages.length) {
            available.forEach(language => {
                if (![...select.options].some(option => option.value === language.code))
                    select.add(new Option(language.name, language.code));
            });
        }
        [...select.options].forEach(option => {
            option.disabled = !availableForSelection(available, option.value);
            option.dataset.label ||= option.textContent;
            option.textContent = option.dataset.label + (option.disabled ? " — unavailable" : "");
        });
        const label = available.some(language => language.source === "catalog") ? "Source audio: " : "Verified audio: ";
        audioSummary = available.length ? label + available.map(language => language.name).join(", ") :
            "No labelled audio tracks found. Choose tracks manually to inspect this video.";
        refreshDialog();
        const tile = qualityPicker.closest(".cn-tile");
        if (tile && available.length) tile.dataset.verifiedLanguages = available.map(language => language.code).join(",");
        applyFilter();
    }
    window.CinemaAudio = {selectionFor, prepareForm, pickerFor, applyAvailable, availableForSelection, reportError};
    document.addEventListener("submit", event => {
        const form = event.target;
        prepareForm(form);
        if (!dialog || event.defaultPrevented) return;
        const qualityPicker = qualityPickerFor(form);
        const movie = form.matches("[data-audio-prompt]");
        const manual = !!qualityPicker?.querySelector(".cn-manual-tracks").checked;
        if (!movie && !(manual && form.elements.namedItem("download_type"))) return;
        if (confirmed.delete(form)) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        if (dialog.open) return;
        movieForm = form;
        movieSubmitter = event.submitter;
        const select = dialog.querySelector("select");
        [...select.options].forEach(option => {
            option.disabled = false;
            option.textContent = option.dataset.label || option.textContent;
        });
        checkedChoice = selectionFor(form);
        select.value = checkedChoice;
        describeAudio(select);
        tracks = [];
        renderTracks();
        checking = true;
        dialog.querySelector("[data-track-toggle]").checked = manual;
        dialog.querySelector("[data-track-choice]").hidden = !movie;
        dialog.querySelector("#cn-track-dialog-name").textContent =
            form.closest(".cn-tile")?.dataset.name || document.querySelector(".cn-series-hero h1").textContent;
        refreshDialog();
        dialog.showModal();
        window.CinemaQuality.load(qualityPicker, form);
    }, true);
    if (dialog) {
        dialog.querySelector("[data-audio-cancel]").addEventListener("click", () => dialog.close());
        // Only the backdrop closes it: a click on the sheet's padding would lose the choice.
        window.CN.closeOnBackdrop(dialog);
        dialog.addEventListener("close", () => {
            if (dialog.open) return;
            const quality = qualityPickerFor(movieForm);
            if (quality) {
                quality._generation = (quality._generation || 0) + 1;
                quality.querySelector(".cn-quality-check").disabled = false;
            }
            movieForm = movieSubmitter = null;
        });
        dialog.querySelector("select").addEventListener("change", event => {
            describeAudio(event.target);
            field(movieForm, "audio_language", event.target.value);
            refreshDialog();
        });
        dialog.querySelector("[data-track-toggle]").addEventListener("change", () => refreshDialog());
        dialog.querySelector("[data-audio-download]").addEventListener("click", () => {
            const manual = dialog.querySelector("[data-track-toggle]").checked;
            const ticked = [...dialog.querySelectorAll("#cn-track-groups input:checked")].map(input => Number(input.value));
            const chosen = tracks.filter(track => ticked.includes(track.index));
            if (manual && tracks.length && !chosen.length) {
                refreshDialog("Select at least one track.");
                return;
            }
            field(movieForm, "audio_language", manual ? checkedChoice : dialog.querySelector("select").value);
            field(movieForm, "chosen_tracks", manual && tracks.length ? JSON.stringify(chosen) : "");
            qualityPickerFor(movieForm).querySelector(".cn-manual-tracks").checked = manual;
            dialog.querySelector("select").disabled = true;
            dialog.querySelector("[data-audio-download]").disabled = true;
            confirmed.add(movieForm);
            if (movieSubmitter) movieForm.requestSubmit(movieSubmitter);
            else movieForm.requestSubmit();
        });
    }
    // Some providers cannot switch language at all (no per-episode/per-title language data):
    // the filter would only be a button that does nothing, so hide it and reset the choice.
    function hideFilterWithoutLanguageData() {
        const items = document.querySelectorAll("#cn-results .cn-tile, .cn-ep");
        if (!items.length) return;
        const hasData = [...items].some(item => codes(item.dataset.verifiedLanguages || item.dataset.languages).length);
        if (hasData) return;
        selected = "auto";
        document.querySelectorAll("[data-language-filter]").forEach(filter => { filter.hidden = true; });
    }
    document.addEventListener("DOMContentLoaded", function () {
        hideFilterWithoutLanguageData();
        document.querySelectorAll("[data-language-filter]").forEach(filter => filter.addEventListener("click", event => {
            const button = event.target.closest("[data-audio-language]");
            if (button) setFilter(button.dataset.audioLanguage);
        }));
        document.getElementById("cn-kinds")?.addEventListener("click", applyFilter);
        applyFilter();
    });
})();
