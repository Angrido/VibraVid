# 07.05.26

import logging

from .clients.radarr_client import RadarrClient
from .clients.sonarr_client import SonarrClient

logger = logging.getLogger("ARR")


def poster_url(images: list[dict] | None, cover_type: str = "poster") -> str:
    for image in images or []:
        url = str(image.get("remoteUrl") or "")
        if image.get("coverType") == cover_type and url.startswith(("https://", "http://")):
            return url
    return ""


class ArrProcessorService:
    def __init__(
        self,
        sonarr: SonarrClient,
        radarr: RadarrClient,
        *,
        tags_mode: str = "BLACKLIST",
        active_tag_ids: list[int] | None = None,
    ):
        self.sonarr = sonarr
        self.radarr = radarr
        self.tags_mode = tags_mode.upper()  # BLACKLIST | WHITELIST
        self.active_tag_ids: list[int] = active_tag_ids or []

        # Tag maps {id: label_lowercase}
        self._sonarr_tags: dict[int, str] = {}
        self._radarr_tags: dict[int, str] = {}
        self._logged_skipped: set[str] = set()

    # ── public ───────────────────────────────────────────

    def get_missing_items(self) -> list[dict]:
        """Return all missing items (series + movies) ready for download."""
        self._logged_skipped.clear()
        self._sonarr_tags = self.sonarr.get_tags_map() if self.sonarr else {}
        self._radarr_tags = self.radarr.get_tags_map() if self.radarr else {}

        items: list[dict] = []

        if self.sonarr:
            try:
                sonarr_items = self._sonarr_items(self.sonarr.get_all_missing())
                items.extend(sonarr_items)
            except Exception as exc:
                logger.error(f"Failed to fetch Sonarr missing: {exc}")

        if self.radarr:
            try:
                radarr_items = self._radarr_items(self.radarr.get_all_missing())
                items.extend(radarr_items)
            except Exception as exc:
                logger.error(f"Failed to fetch Radarr missing: {exc}")

        return items

    def items_from(self, episodes: list[dict], movies: list[dict]) -> list[dict]:
        return self._sonarr_items(episodes) + self._radarr_items(movies)

    # ── Sonarr ───────────────────────────────────────────

    def _sonarr_items(self, records: list[dict]) -> list[dict]:
        reduced: list[dict] = []

        for elem in records:
            if self._filter_sonarr(elem):
                self._reduce_sonarr(reduced, elem)

        for serie in reduced:
            serie["provider"] = self._extract_provider(serie["tags"], "sonarr")
            serie["seasons"].sort(key=lambda s: s["number"])
            for season in serie["seasons"]:
                season["episodes"].sort(key=lambda e: (e["seasonNumber"], e["episodeNumber"]))

        return reduced

    def _filter_sonarr(self, elem: dict) -> bool:
        return self.allowed_by_tags(elem["series"]["title"], elem["series"]["tags"], "sonarr", elem["seasonNumber"])

    def _reduce_sonarr(self, base: list[dict], elem: dict) -> None:
        serie = next((s for s in base if s["id"] == elem["series"]["id"]), None)
        if not serie:
            serie = {
                "content_type": "serie",
                "title": elem["series"]["title"],
                "path": elem["series"]["path"],
                "id": elem["series"]["id"],
                "tags": elem["series"]["tags"],
                "year": elem["series"].get("year"),
                "tmdbId": elem["series"].get("tmdbId"),
                "tvdbId": elem["series"].get("tvdbId"),
                "imdbId": elem["series"].get("imdbId"),
                "poster": poster_url(elem["series"].get("images")),
                "monitored": elem["series"].get("monitored", True),
                "seasons": [],
            }
            base.append(serie)

        season = next((s for s in serie["seasons"] if s["number"] == elem["seasonNumber"]), None)
        if not season:
            season = {"number": elem["seasonNumber"], "episodes": []}
            serie["seasons"].append(season)

        season["episodes"].append(
            {
                "id": elem["id"],
                "title": elem["title"],
                "seasonNumber": elem["seasonNumber"],
                "episodeNumber": elem["episodeNumber"],
                "absoluteEpisodeNumber": elem.get("absoluteEpisodeNumber"),
                "monitored": elem.get("monitored", True),
                "upcoming": elem.get("upcoming", False),
            }
        )

    # ── Radarr ───────────────────────────────────────────

    def _radarr_items(self, records: list[dict]) -> list[dict]:
        valid: list[dict] = []

        for elem in records:
            if self._filter_radarr(elem):
                valid.append(
                    {
                        "content_type": "movie",
                        "id": elem["id"],
                        "title": elem["title"],
                        "year": elem.get("year"),
                        "path": elem["path"],
                        "tags": elem["tags"],
                        "tmdbId": elem.get("tmdbId"),
                        "imdbId": elem.get("imdbId"),
                        "poster": poster_url(elem.get("images")),
                        "monitored": elem.get("monitored", True),
                        "provider": self._extract_provider(elem["tags"], "radarr"),
                    }
                )

        return valid

    def _filter_radarr(self, elem: dict) -> bool:
        return self.allowed_by_tags(elem["title"], elem.get("tags", []), "radarr")

    # ── utilities ────────────────────────────────────────

    def allowed_by_tags(self, title: str, tag_ids: list, source: str, season_num: int | None = None) -> bool:
        """Tag rules for polling and every webhook alike: whitelist/blacklist, hold/pausa, skip-sN, no specials.

        Without ``season_num`` only the title-wide rules apply (a series is then checked again per season).
        """
        if not self._check_tags_validity(title, tag_ids):
            return False

        tag_names = self._tag_names(source, tag_ids)

        if "hold" in tag_names or "pausa" in tag_names:
            key = f"{title}_hold"
            if key not in self._logged_skipped:
                logger.info(f"'{title}' in PAUSA (remove 'hold' tag to resume)")
                self._logged_skipped.add(key)
            return False

        if season_num is None:
            return True

        # Skip specific seasons (e.g. tag 'skip-s1')
        target_tag = f"skip-s{season_num}"
        if target_tag in tag_names:
            key = f"{title}_skip_{season_num}"
            if key not in self._logged_skipped:
                logger.info(f"Season {season_num} of '{title}' skipped (tag {target_tag})")
                self._logged_skipped.add(key)
            return False

        # Always skip Season 0 (Specials)
        return season_num != 0

    def _tag_names(self, source: str, tag_ids: list) -> list[str]:
        """Labels of ``tag_ids``; webhooks never run get_missing_items, so the map is loaded on first use."""
        if not tag_ids:
            return []
        if source == "sonarr":
            if not self._sonarr_tags and self.sonarr:
                self._sonarr_tags = self.sonarr.get_tags_map() or {}
            tags_map = self._sonarr_tags
        else:
            if not self._radarr_tags and self.radarr:
                self._radarr_tags = self.radarr.get_tags_map() or {}
            tags_map = self._radarr_tags
        return [tags_map.get(t, "") for t in tag_ids]

    def _check_tags_validity(self, title: str, item_tags: list) -> bool:
        item_has_active = any(t in self.active_tag_ids for t in item_tags)

        if self.tags_mode == "BLACKLIST" and item_has_active:
            if title not in self._logged_skipped:
                logger.debug(f"'{title}' skipped (blacklisted tag)")
                self._logged_skipped.add(title)
            return False

        if self.tags_mode == "WHITELIST" and not item_has_active:
            if title not in self._logged_skipped:
                logger.debug(f"'{title}' skipped (no whitelisted tag)")
                self._logged_skipped.add(title)
            return False

        return True

    def _extract_provider(self, tag_ids: list[int], source: str) -> str:
        tags_map = self._sonarr_tags if source == "sonarr" else self._radarr_tags
        for t_id in tag_ids:
            label = tags_map.get(t_id, "")
            if label.startswith("provider-"):
                return label.replace("provider-", "").strip()
        return ""
