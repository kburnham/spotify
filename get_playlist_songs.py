from __future__ import annotations

import argparse
from datetime import date, timedelta
import os
import re

from dotenv import load_dotenv
import pandas as pd
import requests


AUTH_URL = "https://accounts.spotify.com/api/token"
SPOTIFY_API = "https://api.spotify.com/v1"


def get_access_token(client_id: str, client_secret: str) -> str:
    response = requests.post(
        AUTH_URL,
        data={
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
        },
    )
    response.raise_for_status()
    return response.json()["access_token"]


def fetch_all_playlists(username: str, headers: dict) -> pd.DataFrame:
    playlists: list[dict] = []
    url = f"{SPOTIFY_API}/users/{username}/playlists?limit=50"
    while url:
        response = requests.get(url=url, headers=headers)
        response.raise_for_status()
        payload = response.json()
        playlists.extend(payload.get("items", []))
        url = payload.get("next")
    return pd.DataFrame(playlists)


def previous_month_year(today: date) -> tuple[str, int]:
    first_of_month = today.replace(day=1)
    last_month_day = first_of_month - timedelta(days=1)
    return last_month_day.strftime("%B"), last_month_day.year


def current_month_year(today: date) -> tuple[str, int]:
    return today.strftime("%B"), today.year


def select_playlist_by_name(playlists_df: pd.DataFrame, playlist_name: str) -> dict | None:
    if playlists_df.empty:
        return None

    names = playlists_df["name"].fillna("")
    needle = playlist_name.strip().lower()
    exact = playlists_df[names.str.lower() == needle]
    if len(exact) == 1:
        return exact.iloc[0].to_dict()
    if len(exact) > 1:
        print(f"Multiple playlists named '{playlist_name}'. Using the first match.")
        return exact.iloc[0].to_dict()

    partial = playlists_df[names.str.lower().str.contains(re.escape(needle), regex=True)]
    if len(partial) == 1:
        return partial.iloc[0].to_dict()
    if len(partial) > 1:
        matches = ", ".join(partial["name"].tolist())
        print(f"Multiple playlists matched '{playlist_name}': {matches}")
        return None
    return None


def select_target_playlist(
    playlists_df: pd.DataFrame,
    target_month: str,
    target_year: int,
) -> dict | None:
    if playlists_df.empty:
        return None

    names = playlists_df["name"].fillna("")
    httc_df = playlists_df[names.str.lower().str.startswith("httc")].copy()

    pattern = re.compile(r"^httc\s*-\s*([A-Za-z]+)\s+(\d{4})$", re.IGNORECASE)
    matches = httc_df["name"].str.match(pattern)
    httc_df = httc_df[matches]
    if httc_df.empty:
        return None

    parsed = httc_df["name"].apply(lambda name: pattern.match(name))
    httc_df["month"] = parsed.apply(lambda match: match.group(1))
    httc_df["year"] = parsed.apply(lambda match: int(match.group(2)))

    target = httc_df[
        (httc_df["year"] == target_year)
        & (httc_df["month"].str.lower() == target_month.lower())
    ]
    if target.empty:
        return None

    return target.iloc[0].to_dict()


def fetch_playlist_tracks(playlist_id: str, headers: dict) -> list[dict]:
    items: list[dict] = []
    url = f"{SPOTIFY_API}/playlists/{playlist_id}/tracks?limit=100"
    while url:
        response = requests.get(url=url, headers=headers)
        response.raise_for_status()
        payload = response.json()
        items.extend(payload.get("items", []))
        url = payload.get("next")
    return items


def tracks_to_dataframe(track_items: list[dict]) -> pd.DataFrame:
    rows: list[dict] = []
    for item in track_items:
        track = item.get("track") or {}
        artists = track.get("artists") or []
        album = track.get("album") or {}
        rows.append(
            {
                "track_id": track.get("id", ""),
                "track_name": track.get("name", ""),
                "first_artist": artists[0].get("name", "") if artists else "",
                "album_name": album.get("name", ""),
            }
        )
    return pd.DataFrame(rows)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Print songs from a playlist. Defaults to last month's HTTC playlist.",
    )
    parser.add_argument(
        "--current-month",
        action="store_true",
        help="Use the current month instead of the prior month.",
    )
    parser.add_argument(
        "--playlist",
        "-p",
        help="Playlist name to fetch (case-insensitive; unique partial match is ok).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> pd.DataFrame | None:
    args = _parse_args(argv)
    load_dotenv()
    client_id = os.environ.get("SPOTIFY_CLIENT_ID")
    client_secret = os.environ.get("SPOTIFY_CLIENT_SECRET")
    username = os.environ.get("SPOTIFY_USERNAME", "kevinburnham")

    if not client_id or not client_secret:
        raise SystemExit("Missing SPOTIFY_CLIENT_ID or SPOTIFY_CLIENT_SECRET.")

    access_token = get_access_token(client_id, client_secret)
    headers = {"Authorization": f"Bearer {access_token}"}

    playlists_df = fetch_all_playlists(username, headers)
    if playlists_df.empty:
        print("No playlists returned from Spotify.")
        return None

    if args.playlist:
        playlist = select_playlist_by_name(playlists_df, args.playlist)
        if not playlist:
            print(f"No playlist found matching '{args.playlist}'.")
            return None
    else:
        today = date.today()
        if args.current_month:
            target_month, target_year = current_month_year(today)
        else:
            target_month, target_year = previous_month_year(today)
        playlist = select_target_playlist(playlists_df, target_month, target_year)
        if not playlist:
            print(f"No httc playlist found for {target_month} {target_year}.")
            return None

    playlist_id = playlist["id"]
    playlist_name = playlist["name"]
    playlist_url = (playlist.get("external_urls") or {}).get("spotify", "")

    track_items = fetch_playlist_tracks(playlist_id, headers)
    tracks_df = tracks_to_dataframe(track_items)

    print(f"{playlist_name}\n")
    if playlist_url:
        print(f"{playlist_url}\n")
    for row in tracks_df[["track_name", "first_artist"]].to_dict(orient="records"):
        print(f"{row['track_name']} - {row['first_artist']}")

    return tracks_df


if __name__ == "__main__":
    main()
