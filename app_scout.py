"""
Squash Scouting App - Professional Match Preparation Tool

This app scrapes PSA World Tour data to generate comprehensive scouting profiles
for squash opponents, including match history, form analysis, and volatility metrics.

Author: Built for Joeri's match preparation
Run with: streamlit run app_scout.py
"""

import streamlit as st
import requests
from bs4 import BeautifulSoup
import pandas as pd
import numpy as np
from dataclasses import dataclass
from typing import Optional, List, Dict
from datetime import datetime
import time
import re
import json

# Selenium imports for JavaScript rendering
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException
from webdriver_manager.chrome import ChromeDriverManager


# ============================================================================
# DATA CLASSES
# ============================================================================

@dataclass
class Player:
    """Represents a squash player with PSA profile information."""
    name: str
    gender: str
    profile_url: str
    rank: Optional[int]
    nationality: Optional[str] = None
    psa_id: Optional[str] = None


@dataclass
class Match:
    """Represents a single match result."""
    date: datetime
    player: str
    opponent: str
    result: str  # "W" or "L"
    event: Optional[str]
    score: Optional[str]
    round: Optional[str]
    opponent_rank: Optional[int] = None


# ============================================================================
# DEMO MODE - MOCK DATA GENERATION
# ============================================================================

def generate_mock_matches(player_name: str, count: int = 50) -> List[Match]:
    """
    Generate realistic mock match data for demo mode.

    Args:
        player_name: Name of the player
        count: Number of matches to generate

    Returns:
        List of mock Match objects
    """
    import random
    from datetime import timedelta

    opponents = [
        "Paul Coll", "Ali Farag", "Mohamed ElShorbagy", "Diego Elias",
        "Mostafa Asal", "Marwan ElShorbagy", "Joel Makin", "Tarek Momen",
        "Karim Abdel Gawad", "Mazen Hesham", "Omar Mosaad", "Fares Dessouky",
        "Gregoire Marche", "Miguel Rodriguez", "Cesar Salazar", "Raphael Kandra",
        "Borja Golan", "Daryl Selby", "James Willstrop", "Tom Richards"
    ]

    events = [
        "US Open", "British Open", "Qatar Classic", "Canary Wharf Classic",
        "Tournament of Champions", "El Gouna International", "Windy City Open",
        "CIB Egyptian Open", "Manchester Open", "Hong Kong Open",
        "Grasshopper Cup", "Oracle NetSuite Open", "Allam British Open"
    ]

    rounds = ["R128", "R64", "R32", "R16", "QF", "SF", "F"]

    matches = []
    current_date = datetime.now()

    # Generate matches with realistic patterns
    for i in range(count):
        # Date: Go backwards from today
        match_date = current_date - timedelta(days=random.randint(7, 365))

        # Opponent
        opponent = random.choice(opponents)

        # Result: 60% win rate with some streaks
        if i < 5:  # Recent hot streak
            result = "W" if random.random() < 0.75 else "L"
        elif i < 15:  # Recent decent form
            result = "W" if random.random() < 0.65 else "L"
        else:  # Earlier matches more mixed
            result = "W" if random.random() < 0.55 else "L"

        # Event
        event = random.choice(events)

        # Round
        round_choice = random.choice(rounds)

        # Score
        if result == "W":
            games = random.choice([
                "3-0 (11-8, 11-6, 11-9)",
                "3-1 (11-9, 9-11, 11-7, 11-6)",
                "3-2 (11-9, 9-11, 8-11, 11-8, 11-9)",
                "3-1 (11-5, 11-8, 10-12, 11-7)",
                "3-0 (11-7, 11-9, 11-5)"
            ])
        else:
            games = random.choice([
                "0-3 (8-11, 6-11, 9-11)",
                "1-3 (11-9, 9-11, 7-11, 6-11)",
                "2-3 (9-11, 11-9, 11-8, 8-11, 9-11)",
                "1-3 (5-11, 11-8, 8-11, 7-11)",
                "0-3 (7-11, 9-11, 5-11)"
            ])

        # Opponent rank (realistic distribution)
        if random.random() < 0.2:  # 20% top 10
            opp_rank = random.randint(1, 10)
        elif random.random() < 0.5:  # 50% top 50
            opp_rank = random.randint(11, 50)
        elif random.random() < 0.8:  # 80% top 100
            opp_rank = random.randint(51, 100)
        else:  # Rest outside top 100
            opp_rank = random.randint(101, 200)

        matches.append(Match(
            date=match_date,
            player=player_name,  # Use the actual player name
            opponent=opponent,
            result=result,
            event=event,
            score=games,
            round=round_choice,
            opponent_rank=opp_rank
        ))

    # Sort by date (newest first)
    matches.sort(key=lambda m: m.date, reverse=True)

    return matches


# ============================================================================
# HTTP & SCRAPING UTILITIES
# ============================================================================

def fetch_url(url: str, psa_cookie: str = "", max_retries: int = 3) -> requests.Response:
    """
    Fetch a URL with retry logic and proper headers.

    Args:
        url: Target URL to fetch
        psa_cookie: PSA session cookie for authenticated requests
        max_retries: Number of retry attempts on failure

    Returns:
        Response object

    Raises:
        requests.RequestException: On permanent failure
    """
    # Normalize PSA domain typos
    url = url.replace("psasquashtour.com", "psaworldtour.com")

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }

    if psa_cookie:
        headers["Cookie"] = psa_cookie

    for attempt in range(max_retries):
        try:
            response = requests.get(url, headers=headers, timeout=15)
            response.raise_for_status()
            return response
        except requests.RequestException as e:
            if attempt == max_retries - 1:
                raise
            # Exponential backoff
            time.sleep(2 ** attempt)

    raise requests.RequestException(f"Failed to fetch {url} after {max_retries} attempts")


@st.cache_data(ttl=900)
def scrape_rankings_men(psa_cookie: str = "") -> pd.DataFrame:
    """
    Scrape PSA men's rankings.

    Args:
        psa_cookie: PSA session cookie

    Returns:
        DataFrame with columns: rank, name, profile_url, nationality, name_clean

    Raises:
        ValueError: If rankings cannot be parsed
    """
    ranking_urls = [
        "https://www.psaworldtour.com/rankings/men/",
        "https://www.psaworldtour.com/rankings/",
        "https://psaworldtour.com/rankings/"
    ]

    for url in ranking_urls:
        try:
            response = fetch_url(url, psa_cookie)
            soup = BeautifulSoup(response.text, "lxml")
            # Check if we got an error page
            page_text = soup.get_text().lower()
            if "javascript" in page_text and "disable" in page_text:
                continue  # Try next URL
            # Try to find ranking table or card layout
            players = []


            # Method 1: Look for traditional table
            table = soup.find("table")
            if table:
                rows = table.find_all("tr")
                for row in rows[1:]:  # Skip header
                    cols = row.find_all("td")
                    if len(cols) >= 2:
                        rank_text = cols[0].get_text(strip=True)
                        rank = int(rank_text) if rank_text.isdigit() else None

                        # Find player link
                        player_link = cols[1].find("a", href=re.compile(r"/players/view/"))
                        if player_link:
                            name = player_link.get_text(strip=True)
                            profile_url = player_link.get("href")
                            if not profile_url.startswith("http"):
                                profile_url = "https://www.psaworldtour.com" + profile_url

                            # Try to get nationality from flag
                            nationality = None
                            flag = cols[1].find("img", alt=True)
                            if flag:
                                nationality = flag.get("alt", "").strip()

                            players.append({
                                "rank": rank,
                                "name": name,
                                "profile_url": profile_url,
                                "nationality": nationality,
                                "name_clean": name.lower().strip()
                            })

            # Method 2: Look for card/grid layout
            if not players:
                cards = soup.find_all("div", class_=re.compile(r"player|ranking|card", re.I))
                for card in cards:
                    rank_elem = card.find(string=re.compile(r"^\d+$"))
                    player_link = card.find("a", href=re.compile(r"/players/view/"))

                    if rank_elem and player_link:
                        rank = int(rank_elem.strip())
                        name = player_link.get_text(strip=True)
                        profile_url = player_link.get("href")
                        if not profile_url.startswith("http"):
                            profile_url = "https://www.psaworldtour.com" + profile_url

                        players.append({
                            "rank": rank,
                            "name": name,
                            "profile_url": profile_url,
                            "nationality": None,
                            "name_clean": name.lower().strip()
                        })
            for player in players:
                # Validate player data
                if not player.get("name") or "javascript" in player.get("name", "").lower():
                    continue
                if player.get("rank") and (player["rank"] < 1 or player["rank"] > 1000):
                    continue  # Invalid rank
            if players:
                df = pd.DataFrame(players)
                st.success(f"✅ Successfully loaded rankings with {len(df)} players")
                return df

        except Exception as e:
            continue

    # If we get here, parsing failed
    raise ValueError(
        "Could not scrape PSA rankings (site may require login or is JS-only right now). "
        "Try pasting the player's full PSA profile URL instead."
    )


def resolve_player(psa_cookie: str, raw_input: str, gender: str = "men") -> Player:
    """
    Resolve a player from name or PSA profile URL.
    """
    # Check if input is a direct PSA profile URL
    if "psaworldtour.com/players/view/" in raw_input or "psasquashtour.com/players/view/" in raw_input:
        # Extract PSA ID
        match = re.search(r"/players/view/(\d+)", raw_input)
        if not match:
            raise ValueError("Invalid PSA profile URL format")

        psa_id = match.group(1)
        profile_url = f"https://www.psaworldtour.com/players/view/{psa_id}"

        try:
            response = fetch_url(profile_url, psa_cookie)
            soup = BeautifulSoup(response.text, "lxml")

            # IMPROVED NAME EXTRACTION
            name = None

            # Method 1: Look for player name in h1 tags
            h1_tags = soup.find_all("h1")
            for h1 in h1_tags:
                text = h1.get_text(strip=True)
                if text and "javascript" not in text.lower() and "disable" not in text.lower():
                    name = text
                    break

            # Method 2: Look in title tag
            if not name:
                title = soup.find("title")
                if title:
                    name = title.get_text(strip=True)
                    # Clean up title
                    name = re.sub(r"\s*[|-].*PSA.*", "", name)
                    name = re.sub(r"Profile.*", "", name).strip()

            # Method 3: Look for meta tags with player name
            if not name:
                meta_name = soup.find("meta", property="og:title")
                if meta_name and meta_name.get("content"):
                    name = meta_name.get("content")
                    name = re.sub(r"\s*[|-].*PSA.*", "", name)

            # Method 4: Final fallback
            if not name or "javascript" in name.lower() or "disable" in name.lower():
                # Extract from URL or use generic name
                name_match = re.search(r"/players/view/\d+/([^/?]+)", raw_input)
                if name_match:
                    name = name_match.group(1).replace("-", " ").title()
                else:
                    name = f"Player {psa_id}"

            # Rank will be None initially, try to augment later
            return Player(
                name=name,
                gender=gender,
                profile_url=profile_url,
                rank=None,
                psa_id=psa_id
            )

        except Exception as e:
            raise ValueError(f"Could not fetch PSA profile: {e}")

    # Rest of the function remains the same...

    # Otherwise, search by name in rankings
    try:
        rankings_df = scrape_rankings_men(psa_cookie)
    except ValueError as e:
        raise ValueError(f"Cannot resolve player by name: {e}")

    search_name = raw_input.lower().strip()

    # Try exact match
    exact_matches = rankings_df[rankings_df["name_clean"] == search_name]
    if len(exact_matches) == 1:
        row = exact_matches.iloc[0]
        psa_id = re.search(r"/players/view/(\d+)", row["profile_url"])
        return Player(
            name=row["name"],
            gender=gender,
            profile_url=row["profile_url"],
            rank=row["rank"],
            nationality=row.get("nationality"),
            psa_id=psa_id.group(1) if psa_id else None
        )

    # Try substring match
    substring_matches = rankings_df[rankings_df["name_clean"].str.contains(search_name, regex=False)]
    if len(substring_matches) == 1:
        row = substring_matches.iloc[0]
        psa_id = re.search(r"/players/view/(\d+)", row["profile_url"])
        return Player(
            name=row["name"],
            gender=gender,
            profile_url=row["profile_url"],
            rank=row["rank"],
            nationality=row.get("nationality"),
            psa_id=psa_id.group(1) if psa_id else None
        )
    elif len(substring_matches) > 1:
        names = ", ".join(substring_matches["name"].tolist()[:5])
        raise ValueError(f"Multiple players match '{raw_input}': {names}. Be more specific or use PSA profile URL.")

    raise ValueError(
        f"Player '{raw_input}' not found in PSA rankings. "
        "Use exact PSA spelling or paste their full PSA profile URL."
    )


def scrape_player_matches(player: Player, psa_cookie: str = "", limit: int = 50) -> List[Match]:
    """
    Scrape match history for a player using Selenium for JavaScript rendering.

    Args:
        player: Player object
        psa_cookie: PSA session cookie string
        limit: Maximum number of matches to return

    Returns:
        List of Match objects, sorted newest first

    Raises:
        ValueError: If match history cannot be scraped
    """
    return scrape_player_matches_selenium(player, psa_cookie, limit)


def scrape_player_matches_selenium(player: Player, psa_cookie: str = "", limit: int = 50) -> List[Match]:
    """
    Scrape match history using Selenium WebDriver to handle JavaScript rendering.

    Args:
        player: Player object
        psa_cookie: PSA session cookie string
        limit: Maximum number of matches to return

    Returns:
        List of Match objects, sorted newest first

    Raises:
        ValueError: If match history cannot be scraped
    """
    driver = None

    try:
        # Setup Chrome options for headless mode
        chrome_options = Options()
        chrome_options.add_argument('--headless=new')
        chrome_options.add_argument('--no-sandbox')
        chrome_options.add_argument('--disable-dev-shm-usage')
        chrome_options.add_argument('--disable-gpu')
        chrome_options.add_argument('--window-size=1920,1080')
        chrome_options.add_argument('--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36')

        # Initialize WebDriver
        service = Service(ChromeDriverManager().install())
        driver = webdriver.Chrome(service=service, options=chrome_options)

        # Navigate to PSA homepage first to set cookies
        driver.get("https://www.psaworldtour.com")
        time.sleep(1)

        # Add cookies if provided
        if psa_cookie:
            # Parse cookie string and add each cookie
            cookie_pairs = psa_cookie.split(';')
            for pair in cookie_pairs:
                pair = pair.strip()
                if '=' in pair:
                    name, value = pair.split('=', 1)
                    try:
                        driver.add_cookie({
                            'name': name.strip(),
                            'value': value.strip(),
                            'domain': '.psaworldtour.com'
                        })
                    except Exception:
                        # Some cookies may fail, continue with others
                        pass

        # Navigate to player profile page
        driver.get(player.profile_url)

        # Wait for page to load and JavaScript to render
        wait = WebDriverWait(driver, 10)

        # Try different strategies to find match data
        matches = []

        # Strategy 1: Wait for results table/section to load
        try:
            # Wait for any element that might contain match data
            wait.until(lambda d: len(d.find_elements(By.TAG_NAME, "table")) > 0 or
                                len(d.find_elements(By.CLASS_NAME, "match")) > 0 or
                                len(d.find_elements(By.CLASS_NAME, "result")) > 0)
            time.sleep(2)  # Extra time for dynamic content
        except TimeoutException:
            pass

        # Get page source after JavaScript rendering
        soup = BeautifulSoup(driver.page_source, "lxml")

        # Strategy 2: Try to find results/matches section
        # Look for tables with match data
        tables = soup.find_all("table")

        for table in tables:
            # Check if this looks like a results table
            headers = [th.get_text(strip=True).lower() for th in table.find_all("th")]

            if any(keyword in " ".join(headers) for keyword in ["date", "opponent", "result", "match", "score"]):
                rows = table.find_all("tr")[1:]  # Skip header

                for row in rows:
                    try:
                        cols = row.find_all("td")
                        if len(cols) < 3:
                            continue

                        # Parse date
                        date_text = cols[0].get_text(strip=True)
                        try:
                            match_date = pd.to_datetime(date_text, errors="coerce")
                            if pd.isna(match_date):
                                continue
                        except:
                            continue

                        # Find opponent link
                        opponent_link = row.find("a", href=re.compile(r"/players/view/"))
                        if not opponent_link:
                            continue
                        opponent = opponent_link.get_text(strip=True)

                        # Parse result (W/L)
                        result_text = row.get_text().lower()
                        if "won" in result_text or "win" in result_text or "w" in result_text:
                            result = "W"
                        elif "lost" in result_text or "loss" in result_text or "l" in result_text:
                            result = "L"
                        else:
                            # Try to infer from score
                            score_match = re.search(r"(\d+)-(\d+)", result_text)
                            if score_match:
                                s1, s2 = int(score_match.group(1)), int(score_match.group(2))
                                result = "W" if s1 > s2 else "L"
                            else:
                                continue

                        # Extract event name
                        event = None
                        for link in row.find_all("a"):
                            if "/players/view/" not in link.get("href", ""):
                                event = link.get_text(strip=True)
                                break

                        # Extract score
                        score = None
                        score_match = re.search(r"(\d+-\d+(?:,?\s*\d+-\d+)*)", row.get_text())
                        if score_match:
                            score = score_match.group(1)

                        # Extract round
                        round_text = row.get_text().upper()
                        round_val = None
                        for r in ["R128", "R64", "R32", "R16", "QF", "SF", "F"]:
                            if r in round_text:
                                round_val = r
                                break

                        matches.append(Match(
                            date=match_date,
                            player=player.name,
                            opponent=opponent,
                            result=result,
                            event=event,
                            score=score,
                            round=round_val
                        ))

                    except Exception:
                        continue

        # Strategy 3: Look for div-based match listings (card layout)
        if not matches:
            match_cards = soup.find_all(["div", "article"], class_=re.compile(r"match|result|game", re.I))

            for card in match_cards[:limit]:
                try:
                    # Try to extract match info from card layout
                    date_elem = card.find(string=re.compile(r"\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2}"))
                    opponent_link = card.find("a", href=re.compile(r"/players/view/"))

                    if date_elem and opponent_link:
                        match_date = pd.to_datetime(date_elem, errors="coerce")
                        if pd.isna(match_date):
                            continue

                        opponent = opponent_link.get_text(strip=True)

                        # Determine result
                        card_text = card.get_text().lower()
                        if "won" in card_text or "win" in card_text:
                            result = "W"
                        elif "lost" in card_text or "loss" in card_text:
                            result = "L"
                        else:
                            continue

                        matches.append(Match(
                            date=match_date,
                            player=player.name,
                            opponent=opponent,
                            result=result,
                            event=None,
                            score=None,
                            round=None
                        ))
                except Exception:
                    continue

        if not matches:
            raise ValueError("No match data found on player profile. The page may require login or data is loaded differently.")

        # Sort by date (newest first) and limit
        matches.sort(key=lambda m: m.date, reverse=True)
        return matches[:limit]

    except Exception as e:
        raise ValueError(f"Could not scrape match history with Selenium: {str(e)}")

    finally:
        # Always close the browser
        if driver:
            try:
                driver.quit()
            except:
                pass

@st.cache_data(ttl=900)
def build_name_to_rank_map(psa_cookie: str = "") -> Dict[str, int]:
    """
    Build a mapping of player names to their current rank.

    Args:
        psa_cookie: PSA session cookie

    Returns:
        Dictionary mapping normalized player names to ranks
    """
    try:
        rankings_df = scrape_rankings_men(psa_cookie)
        return dict(zip(rankings_df["name_clean"], rankings_df["rank"]))
    except:
        # Return empty dict if scraping fails
        return {}


def attach_opponent_ranks(matches: List[Match], name_to_rank: Dict[str, int]) -> None:
    """
    Attach opponent rank to each match (modifies matches in place).

    Args:
        matches: List of Match objects
        name_to_rank: Dictionary mapping names to ranks
    """
    for match in matches:
        opponent_clean = match.opponent.lower().strip()
        if opponent_clean in name_to_rank:
            match.opponent_rank = name_to_rank[opponent_clean]


# ============================================================================
# ANALYTICS & FEATURES
# ============================================================================

def compute_recent_form(matches: List[Match], window: int = 12) -> float:
    """
    Compute win rate over recent matches.

    Args:
        matches: List of Match objects (should be sorted newest first)
        window: Number of recent matches to consider

    Returns:
        Win rate as float between 0 and 1
    """
    if not matches:
        return 0.5

    recent = matches[:window]
    wins = sum(1 for m in recent if m.result == "W")
    return wins / len(recent)


def volatility_metrics(matches: List[Match]) -> Dict[str, Optional[int]]:
    """
    Compute volatility metrics: best scalp and worst loss.

    Args:
        matches: List of Match objects with opponent_rank attached

    Returns:
        Dictionary with best_scalp_rank, worst_loss_rank, volatility_score
    """
    wins = [m for m in matches if m.result == "W" and m.opponent_rank is not None]
    losses = [m for m in matches if m.result == "L" and m.opponent_rank is not None]

    best_scalp_rank = min([m.opponent_rank for m in wins]) if wins else None
    worst_loss_rank = max([m.opponent_rank for m in losses]) if losses else None

    volatility_score = None
    if best_scalp_rank is not None and worst_loss_rank is not None:
        volatility_score = worst_loss_rank - best_scalp_rank

    return {
        "best_scalp_rank": best_scalp_rank,
        "worst_loss_rank": worst_loss_rank,
        "volatility_score": volatility_score
    }


# ============================================================================
# NARRATIVE GENERATION
# ============================================================================

def heuristic_summary(player: Player, form: float, volo: Dict) -> str:
    """
    Generate a heuristic scouting narrative.

    Args:
        player: Player object
        form: Recent form (win rate)
        volo: Volatility metrics dictionary

    Returns:
        Plain-text scouting narrative
    """
    rank_str = f"WR#{player.rank}" if player.rank else "unranked/data unavailable"
    form_pct = f"{form * 100:.1f}%"

    # Form assessment
    if form >= 0.65:
        form_desc = "hot form - winning consistently"
    elif form >= 0.45:
        form_desc = "average form - mixed results"
    else:
        form_desc = "cold form - struggling for wins"

    narrative = f"**{player.name}** ({rank_str}) is currently in {form_desc} with a {form_pct} win rate over recent matches.\n\n"

    # Volatility assessment
    best_scalp = volo.get("best_scalp_rank")
    worst_loss = volo.get("worst_loss_rank")
    vol_score = volo.get("volatility_score")

    if best_scalp and worst_loss and vol_score:
        narrative += f"**Volatility Analysis:** This player shows {'HIGH' if vol_score > 80 else 'MODERATE' if vol_score > 40 else 'LOW'} volatility (score: {vol_score}). "
        narrative += f"They have beaten opponents as high as WR#{best_scalp} but also lost to players ranked WR#{worst_loss}. "

        if vol_score > 80:
            narrative += "This is a dangerous, unpredictable opponent who can spike on their day or collapse unexpectedly. "
        elif vol_score > 40:
            narrative += "Performance varies - they can be dangerous but also vulnerable. "
        else:
            narrative += "Relatively consistent performer within their ranking band. "
    else:
        narrative += "**Volatility Analysis:** Insufficient ranked-opponent data to assess volatility. "

    narrative += "\n\n**Tactical Considerations:**\n"
    narrative += "• **Tempo Control:** Don't let them reset rallies with high lobs to buy time. "
    narrative += "Apply constant pressure to deny recovery.\n"
    narrative += "• **Court Position:** Avoid feeding easy floats that let them step back onto the T. "
    narrative += "Attack behind them with dying length and sharp angles.\n"
    narrative += "• **Pace:** If they try to slow the match down and drag you long, "
    narrative += "counter with crisp volleys and accelerate to the front.\n"
    narrative += "• **Structure:** Watch if they rely on straight drives to set up short shots. "
    narrative += "Intercept early and take the ball before they can dictate.\n"
    narrative += "• **Mental Game:** Stay patient in 4th/5th games. "
    narrative += "Some players frustrate by resetting instead of finishing - don't get drawn into their rhythm.\n\n"

    narrative += "**Game Plan:** Deny them space to control tempo, "
    narrative += "attack when they go high, maintain front-court pressure, and be ready for either "
    narrative += "their A-game or collapse depending on which version shows up today."

    return narrative


def deepseek_summary(api_key: str, user_prompt: str, base_data: str) -> Optional[str]:
    """
    Generate AI-polished scouting narrative using DeepSeek with custom user prompt.

    Args:
        api_key: DeepSeek API key
        user_prompt: User's custom system prompt/instructions for DeepSeek
        base_data: Base heuristic summary and stats to work with

    Returns:
        AI-generated narrative, or None on failure
    """
    if not api_key:
        return None

    try:
        url = "https://api.deepseek.com/v1/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}"
        }

        payload = {
            "model": "deepseek-chat",
            "messages": [
                {
                    "role": "system",
                    "content": user_prompt
                },
                {
                    "role": "user",
                    "content": base_data
                }
            ],
            "temperature": 0.4,
            "max_tokens": 800
        }

        response = requests.post(url, headers=headers, json=payload, timeout=30)
        response.raise_for_status()

        result = response.json()
        return result["choices"][0]["message"]["content"]

    except Exception as e:
        st.warning(f"DeepSeek API call failed: {e}. Using heuristic summary.")
        return None


# ============================================================================
# STREAMLIT UI
# ============================================================================

def main():
    st.set_page_config(
        page_title="Squash Scouting Pro",
        page_icon="🎾",
        layout="wide",
        initial_sidebar_state="expanded"
    )

    # Custom CSS for professional styling
    st.markdown("""
        <style>
        /* Main title styling */
        .main-title {
            font-size: 3rem;
            font-weight: 700;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
            margin-bottom: 0.5rem;
        }
        
        /* Subtitle styling */
        .subtitle {
            color: #6c757d;
            font-size: 1.1rem;
            margin-bottom: 2rem;
            font-weight: 300;
        }
        
        /* Card styling */
        .stMetric {
            background-color: #f8f9fa;
            padding: 1rem;
            border-radius: 0.5rem;
            border-left: 4px solid #667eea;
        }
        
        /* Sidebar styling */
        [data-testid="stSidebar"] {
            background-color: #f8f9fa;
        }
        
        /* Button styling */
        .stButton>button {
            width: 100%;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            font-weight: 600;
            padding: 0.75rem;
            border-radius: 0.5rem;
            border: none;
            transition: transform 0.2s;
        }
        
        .stButton>button:hover {
            transform: translateY(-2px);
            box-shadow: 0 4px 12px rgba(102, 126, 234, 0.4);
        }
        
        /* Text input styling */
        .stTextInput>div>div>input {
            border-radius: 0.5rem;
            border: 2px solid #e9ecef;
            padding: 0.75rem;
        }
        
        .stTextInput>div>div>input:focus {
            border-color: #667eea;
            box-shadow: 0 0 0 0.2rem rgba(102, 126, 234, 0.25);
        }
        
        /* Text area styling */
        .stTextArea>div>div>textarea {
            border-radius: 0.5rem;
            border: 2px solid #e9ecef;
            font-family: 'Courier New', monospace;
            font-size: 0.9rem;
        }
        
        .stTextArea>div>div>textarea:focus {
            border-color: #667eea;
            box-shadow: 0 0 0 0.2rem rgba(102, 126, 234, 0.25);
        }
        
        /* Section headers */
        h2, h3 {
            color: #2c3e50;
            font-weight: 600;
            margin-top: 1.5rem;
        }
        
        /* Success/Error messages */
        .stSuccess {
            background-color: #d4edda;
            border-left: 4px solid #28a745;
            border-radius: 0.5rem;
        }
        
        .stError {
            background-color: #f8d7da;
            border-left: 4px solid #dc3545;
            border-radius: 0.5rem;
        }
        
        /* Info messages */
        .stInfo {
            background-color: #d1ecf1;
            border-left: 4px solid #17a2b8;
            border-radius: 0.5rem;
        }
        
        /* Warning messages */
        .stWarning {
            background-color: #fff3cd;
            border-left: 4px solid #ffc107;
            border-radius: 0.5rem;
        }
        
        /* Dataframe styling */
        .dataframe {
            border-radius: 0.5rem;
            overflow: hidden;
        }
        
        /* Link buttons */
        .stLinkButton>button {
            background-color: #f8f9fa;
            color: #667eea;
            border: 2px solid #667eea;
        }
        
        .stLinkButton>button:hover {
            background-color: #667eea;
            color: white;
        }
        </style>
    """, unsafe_allow_html=True)

    # Professional title with gradient
    st.markdown('<h1 class="main-title">🎾 Squash Scouting Pro</h1>', unsafe_allow_html=True)
    st.markdown('<p class="subtitle">Professional opponent analysis for match preparation</p>', unsafe_allow_html=True)

    # Sidebar inputs
    st.sidebar.markdown("### ⚙️ Configuration")
    st.sidebar.markdown("---")

    # Demo Mode Toggle
    demo_mode = st.sidebar.checkbox(
        "🧪 Demo Mode (Use Mock Data)",
        value=False,
        help="Enable to test the app with realistic mock data without needing PSA authentication"
    )

    if demo_mode:
        st.sidebar.success("✅ Demo mode active - using mock data")

    st.sidebar.markdown("#### 🔐 Authentication")
    psa_cookie = st.sidebar.text_input(
        "PSA Session Cookie",
        type="password",
        help="Required for accessing some PSA data. Find in browser DevTools > Application > Cookies.",
        placeholder="Paste your PSA session cookie here..."
    )

    st.sidebar.markdown("---")
    st.sidebar.markdown("#### 🤖 AI Enhancement")

    deepseek_key = st.sidebar.text_input(
        "DeepSeek API Key (Optional)",
        type="password",
        help="For AI-enhanced scouting narratives. Leave blank for heuristic generation.",
        placeholder="sk-..."
    )

    # Default prompt example with more space
    default_deepseek_prompt = """You are an elite squash scouting analyst. Your job is to create clear, actionable pre-match opponent briefs for professional players. Focus on tactical insights, tempo control, mental game, and exploitable patterns. Be direct and specific.

Analyze the data provided and create a professional scouting report that includes:
- Key tactical considerations (tempo, court positioning, shot selection)
- Mental game insights (how they handle pressure, endurance in long matches)
- Exploitable weaknesses or patterns
- Specific game plan recommendations

Be concise, tactical, and actionable."""

    # Expandable section for DeepSeek prompt
    with st.sidebar.expander("🎯 Customize AI Instructions", expanded=False):
        st.markdown("**Control how DeepSeek analyzes your opponents**")
        st.caption("This is the 'system prompt' that tells the AI how to think. Edit to change analysis style.")

        deepseek_prompt = st.text_area(
            "AI System Prompt",
            value=default_deepseek_prompt,
            height=400,
            help="Customize how DeepSeek generates your scouting narrative. Write your own instructions to control analysis style, tone, and focus areas.",
            label_visibility="collapsed"
        )

        # Quick prompt templates
        st.markdown("**📋 Quick Templates**")
        col1, col2 = st.columns(2)
        with col1:
            if st.button("🔥 Aggressive", use_container_width=True):
                st.session_state.prompt_template = "aggressive"
        with col2:
            if st.button("🧠 Mental Game", use_container_width=True):
                st.session_state.prompt_template = "mental"

        col3, col4 = st.columns(2)
        with col3:
            if st.button("🔬 Technical", use_container_width=True):
                st.session_state.prompt_template = "technical"
        with col4:
            if st.button("👨‍🏫 Coach Brief", use_container_width=True):
                st.session_state.prompt_template = "coach"

        # Apply template if selected
        if 'prompt_template' not in st.session_state:
            st.session_state.prompt_template = None

        if st.session_state.prompt_template == "aggressive":
            deepseek_prompt = """You are a ruthless squash tactical analyst. Your player wants to dominate and attack. Find EVERY weakness in the opponent. Focus on:
- Where they're vulnerable under pressure
- Shot patterns that can be exploited
- Physical or mental breaking points
- How to suffocate their game plan

Be aggressive and direct. This is war."""
            st.success("✅ Aggressive template applied")
            st.session_state.prompt_template = None

        elif st.session_state.prompt_template == "mental":
            deepseek_prompt = """You are a sports psychologist specializing in squash. Analyze:
- How opponent handles pressure situations
- Mental patterns in close games (11-9, 12-10)
- Fatigue and endurance in 4th/5th games
- Frustration triggers and emotional weaknesses
- Confidence levels after bad calls or lost points

Focus on psychological exploitation and mental game strategy."""
            st.success("✅ Mental game template applied")
            st.session_state.prompt_template = None

        elif st.session_state.prompt_template == "technical":
            deepseek_prompt = """You are a technical squash analyst. Provide precise, data-driven insights:
- Shot selection patterns and percentages
- Court positioning tendencies
- Technical weaknesses in stroke mechanics
- Specific tactical counters for each pattern
- Statistical trends from match history

Be analytical and specific with actionable technical adjustments."""
            st.success("✅ Technical template applied")
            st.session_state.prompt_template = None

        elif st.session_state.prompt_template == "coach":
            deepseek_prompt = """You are Joeri's personal squash coach giving a pre-match briefing. Be direct, practical, and focused on what Joeri needs to do TODAY to win:
- 3-5 key tactical points
- What to do if losing the first game
- How to close out if ahead
- Specific sequences to practice before the match

Talk like a coach, not a textbook."""
            st.success("✅ Coach brief template applied")
            st.session_state.prompt_template = None

    st.sidebar.markdown("---")
    st.sidebar.markdown("#### 🎯 Target Opponent")

    player_input = st.sidebar.text_input(
        "Opponent Name or PSA Profile URL",
        placeholder="e.g., 'Joeri Hapers' or 'https://www.psaworldtour.com/players/view/xxxx'",
        help="Enter exact PSA spelling or paste full profile URL"
    )

    st.sidebar.markdown("")
    build_button = st.sidebar.button(
        "🔍 Build Scouting Profile",
        type="primary",
        use_container_width=True
    )

    st.sidebar.markdown("---")
    st.sidebar.markdown("##### 📊 Data Source")
    st.sidebar.caption("PSA World Tour Official")
    st.sidebar.markdown("##### 🎾 Built For")
    st.sidebar.caption("Professional Match Preparation")

    # Main content area
    # In the main function, after building the profile:
    if build_button:
        if not player_input:
            st.error("Please enter an opponent name or PSA profile URL.")
            return

        with st.spinner("Resolving player..."):
            try:
                player = resolve_player(psa_cookie, player_input)

                # VALIDATE PLAYER NAME
                if not player.name or "javascript" in player.name.lower() or "disable" in player.name.lower():
                    st.error(
                        "❌ Could not extract valid player name from PSA website. The site may be blocking access or require authentication.")
                    st.info("💡 Try these solutions:")
                    st.markdown("""
                    - **Add a valid PSA session cookie** in the sidebar
                    - **Use Demo Mode** to test with mock data
                    - **Try a different player** or check the PSA URL
                    - **Wait and try again** - the PSA site might be temporarily unavailable
                    """)
                    return

            except ValueError as e:
                st.error(str(e))
                return

        with st.spinner("Scraping match history..."):
            if demo_mode:
                # Demo mode: Use mock data
                st.info("🧪 Demo Mode: Generating realistic mock match data...")
                time.sleep(1)  # Simulate loading
                matches = generate_mock_matches(player.name, count=50)
                match_scrape_failed = False

                # Add mock rank if not set
                if not player.rank:
                    player.rank = 15  # Mock rank for demo

            else:
                # Real mode: Scrape PSA with Selenium (handles JavaScript)
                try:
                    st.info("🌐 Using Selenium WebDriver to render JavaScript... (may take 5-10 seconds)")
                    matches = scrape_player_matches(player, psa_cookie, limit=80)
                    match_scrape_failed = False
                except ValueError as e:
                    st.warning(f"⚠️ {str(e)}")
                    st.info("💡 Continuing with limited data. Make sure your PSA session cookie is valid.")
                    matches = []  # Empty matches list
                    match_scrape_failed = True

        with st.spinner("Analyzing performance..."):
            # Build rank map and attach opponent ranks
            name_to_rank = build_name_to_rank_map(psa_cookie)
            attach_opponent_ranks(matches, name_to_rank)

            # Try to augment player rank if not already set
            if player.rank is None and name_to_rank:
                player_clean = player.name.lower().strip()
                if player_clean in name_to_rank:
                    player.rank = name_to_rank[player_clean]

            # Compute analytics
            form_pct = compute_recent_form(matches, window=12)
            volo = volatility_metrics(matches)

        # Generate narrative
        if matches:
            with st.spinner("Generating scouting narrative..."):
                heuristic = heuristic_summary(player, form_pct, volo)

                if deepseek_key and deepseek_prompt:
                    narrative = deepseek_summary(deepseek_key, deepseek_prompt, heuristic) or heuristic
                    narrative_source = "AI-Enhanced (DeepSeek)"
                else:
                    narrative = heuristic
                    narrative_source = "Heuristic Analysis"
        else:
            narrative = None
            narrative_source = None

        # Display results
        if demo_mode:
            st.success(f"✅ 🧪 DEMO profile generated for **{player.name}** (using mock data)")
        elif match_scrape_failed:
            st.warning(f"⚠️ Limited profile generated for **{player.name}** (match data unavailable)")
        else:
            st.success(f"✅ Complete scouting profile generated for **{player.name}**")

        st.markdown("---")

        # Layout: Two columns
        col1, col2 = st.columns([1, 2])

        with col1:
            # Player Card with professional styling
            st.markdown("### 👤 Player Card")

            # Create a nice card effect
            with st.container():
                st.markdown(f"**Name:** {player.name}")
                st.markdown(f"**PSA ID:** {player.psa_id or 'N/A'}")

                if player.rank:
                    st.markdown(f"**Current Rank:** :blue[**WR#{player.rank}**]")
                else:
                    st.markdown(f"**Current Rank:** N/A")

                st.markdown(f"**Nationality:** {player.nationality or 'N/A'}")

                st.markdown("")
                st.link_button("🔗 Open PSA Profile", player.profile_url, use_container_width=True)

            st.markdown("---")

            # Recent Form with visual indicators
            st.markdown("### 📊 Recent Form")

            if matches:
                form_display = f"{form_pct * 100:.1f}%"

                # Color-coded metric
                if form_pct >= 0.65:
                    delta_color = "normal"
                    form_status = "🔥 Hot Form"
                    form_desc = "Winning consistently"
                elif form_pct >= 0.45:
                    delta_color = "off"
                    form_status = "➖ Average Form"
                    form_desc = "Mixed results"
                else:
                    delta_color = "inverse"
                    form_status = "❄️ Cold Form"
                    form_desc = "Struggling"

                st.metric(
                    "Win Rate (Last 12)",
                    form_display,
                    delta=form_desc,
                    delta_color=delta_color
                )

                if form_pct >= 0.65:
                    st.success(form_status)
                elif form_pct >= 0.45:
                    st.info(form_status)
                else:
                    st.warning(form_status)
            else:
                st.info("📊 No match data available")
                st.caption("Add PSA session cookie to see recent form analysis")

            st.markdown("---")

            # Volatility Snapshot with enhanced visuals
            st.markdown("### ⚡ Volatility Analysis")

            if matches:
                best_scalp = volo.get("best_scalp_rank")
                worst_loss = volo.get("worst_loss_rank")
                vol_score = volo.get("volatility_score")

                if best_scalp:
                    st.markdown(f"**🏆 Best Win:** Beat WR#{best_scalp}")
                else:
                    st.markdown("**🏆 Best Win:** N/A")

                if worst_loss:
                    st.markdown(f"**💔 Worst Loss:** Lost to WR#{worst_loss}")
                else:
                    st.markdown("**💔 Worst Loss:** N/A")

                st.markdown("")

                if vol_score:
                    # Visual volatility indicator
                    if vol_score > 80:
                        st.error(f"**Volatility Score:** {vol_score}")
                        st.error("⚠️ **HIGH VOLATILITY**")
                        st.caption("Very unpredictable - can beat top players or lose to lower-ranked opponents")
                    elif vol_score > 40:
                        st.warning(f"**Volatility Score:** {vol_score}")
                        st.warning("⚡ **MODERATE VOLATILITY**")
                        st.caption("Performance can fluctuate significantly")
                    else:
                        st.success(f"**Volatility Score:** {vol_score}")
                        st.success("✓ **LOW VOLATILITY**")
                        st.caption("Consistent performer within ranking band")
                else:
                    st.info("**Volatility Score:** N/A")
                    st.caption("Insufficient ranked-opponent data")
            else:
                st.info("⚡ No volatility data available")
                st.caption("Add PSA session cookie to see volatility analysis")

        with col2:
            # Scouting Notes with professional card
            st.markdown("### 📝 Scouting Notes")

            if matches:
                # Source badge
                if deepseek_key and deepseek_prompt:
                    st.markdown(f"<span style='background-color: #667eea; color: white; padding: 0.25rem 0.75rem; border-radius: 1rem; font-size: 0.85rem;'>🤖 AI-Enhanced (DeepSeek)</span>", unsafe_allow_html=True)
                else:
                    st.markdown(f"<span style='background-color: #6c757d; color: white; padding: 0.25rem 0.75rem; border-radius: 1rem; font-size: 0.85rem;'>📊 Heuristic Analysis</span>", unsafe_allow_html=True)

                st.markdown("")

                # Display narrative in a container for better styling
                with st.container():
                    st.markdown(narrative)
            else:
                st.info("📝 Limited profile - match data required for full scouting analysis")
                st.markdown(f"""
                **Basic Information Available:**
                - Player: {player.name}
                - PSA ID: {player.psa_id or 'N/A'}
                - Current Rank: {f'WR#{player.rank}' if player.rank else 'N/A'}
                
                **To unlock full scouting analysis:**
                1. Add your PSA session cookie in the sidebar
                2. Rebuild the profile
                
                **What you'll get with match data:**
                - Recent form analysis (win rate)
                - Volatility metrics (danger score)
                - AI-powered tactical insights
                - Complete match history table
                - Opponent ranking analysis
                """)

            st.markdown("---")

            # Match History Table with enhanced styling
            st.markdown("### 📋 Recent Match History")

            if matches:
                # Convert matches to DataFrame
                match_data = []
                for m in matches:
                    match_data.append({
                        "📅 Date": m.date.strftime("%Y-%m-%d"),
                        "🎾 Opponent": m.opponent,
                        "Result": "🟢 W" if m.result == "W" else "🔴 L",
                        "Round": m.round or "—",
                        "🏆 Event": m.event or "—",
                        "Score": m.score or "—",
                        "Opp. Rank": f"WR#{m.opponent_rank}" if m.opponent_rank else "—"
                    })

                df = pd.DataFrame(match_data)

                # Style the dataframe
                st.dataframe(
                    df,
                    use_container_width=True,
                    height=450,
                    hide_index=True
                )

                st.caption(f"📊 Showing {len(matches)} most recent matches")
            else:
                st.info("📋 No match history available - PSA session cookie required")
                st.markdown("""
                **How to get match data:**
                
                1. **Get PSA Session Cookie:**
                   - Open psaworldtour.com in browser
                   - Log in with your PSA account
                   - Press F12 → Console tab
                   - Type: `document.cookie`
                   - Copy the output
                
                2. **Add to sidebar:**
                   - Paste cookie in "PSA Session Cookie" field
                   - Rebuild profile
                
                3. **View full data:**
                   - Match history table
                   - Opponent rankings
                   - Volatility analysis
                   - Form metrics
                """)

        # Warning if ranking data incomplete
        if not name_to_rank:
            st.warning(
                "⚠️ Ranking data may be incomplete because PSA did not return static ranking HTML. "
                "Try again later or confirm your session cookie is valid."
            )

        if not psa_cookie:
            st.info(
                "💡 Some match info may be limited. Provide a valid PSA session cookie for best results."
            )

    else:
        # Initial state - show instructions with professional cards

        # Hero section
        col_left, col_right = st.columns([2, 1])

        with col_left:
            st.info("👈 **Enter an opponent's name or PSA profile URL in the sidebar to generate a scouting profile**")

            st.success("💡 **Want to test without PSA login? Enable 🧪 Demo Mode in the sidebar to use realistic mock data!**")

            st.markdown("")
            st.markdown("### 🎯 What This Tool Provides")

            # Feature cards
            col_a, col_b = st.columns(2)

            with col_a:
                st.markdown("""
                **📊 Performance Analytics**
                - Current world ranking & bio
                - Win rate & recent form
                - Match history table
                
                **⚡ Volatility Metrics**
                - Best wins vs. worst losses
                - Unpredictability score
                - Danger assessment
                """)

            with col_b:
                st.markdown("""
                **🎯 Tactical Intelligence**
                - Pre-match scouting brief
                - Tempo control insights
                - Mental game analysis
                
                **🤖 AI Enhancement**
                - Customizable DeepSeek prompts
                - Multiple analysis styles
                - Professional narratives
                """)

        st.markdown("---")

        # How to use section with visual steps
        st.markdown("### 🚀 How to Use")

        step1, step2, step3 = st.columns(3)

        with step1:
            st.markdown("""
            #### 1️⃣ Setup
            - Add PSA cookie (Recommended)
            - Add DeepSeek API key (Recommended)
            - Customize AI prompt (Recommended)
            """)

        with step2:
            st.markdown("""
            #### 2️⃣ Search
            - Enter opponent name
            - OR paste PSA profile URL
            - Click "Build Profile"
            """)

        with step3:
            st.markdown("""
            #### 3️⃣ Analyze
            - Review player card & form
            - Check volatility score
            - Read tactical brief
            """)

        st.markdown("---")

        # Example queries
        st.markdown("### 💡 Example Queries")

        col1, col2, col3 = st.columns(3)

        with col1:
            st.code("Gelatoni (⚠️invalid)", language=None)
            st.caption("By player name")

        with col2:
            st.code("Joeri Hapers", language=None)
            st.caption("Full name search")

        with col3:
            st.code("https://psaworldtour.com/players/view/1234", language=None)
            st.caption("Direct PSA URL")

        st.markdown("---")

        # Key features highlight
        st.markdown("### ⭐ Key Features")

        feat1, feat2, feat3, feat4 = st.columns(4)

        with feat1:
            st.markdown("""
            **🎯 Volatility Score**
            
            Identifies dangerous, unpredictable opponents who can spike high or collapse unexpectedly
            """)

        with feat2:
            st.markdown("""
            **📊 Form Analysis**
            
            Win rate tracking over recent matches to assess current performance trends
            """)

        with feat3:
            st.markdown("""
            **🧠 AI Insights**
            
            Customizable prompts for tailored tactical analysis matching your playing style
            """)

        with feat4:
            st.markdown("""
            **🔒 Privacy First**
            
            No data storage • Session-only • Your credentials never saved
            """)

        st.markdown("---")

        # Tips section
        with st.expander("💡 Pro Tips", expanded=False):
            st.markdown("""
            **Testing the App:**
            - Enable 🧪 **Demo Mode** to test with realistic mock data (no PSA login needed!)
            - Try URLs like: `https://www.psaworldtour.com/players/view/2248`
            - Demo mode generates 50 realistic matches with proper stats
            
            **Getting Started:**
            - Use PSA profile URLs for most reliable results
            - PSA cookie unlocks full match history data
            - DeepSeek key enables AI-enhanced narratives
            
            **Understanding Volatility:**
            - Score > 80 = Very unpredictable (dangerous!)
            - Score 40-80 = Moderate variance
            - Score < 40 = Consistent performer
            
            **Customizing AI Analysis:**
            - Click "Customize AI Instructions" in sidebar
            - Try different templates (Aggressive, Technical, Mental, Coach)
            - Write your own prompts for personalized insights
            
            **Troubleshooting:**
            - "Player not found" → Use exact PSA spelling or paste URL
            - "No match data" → PSA cookie required for match history
            - "Ranking incomplete" → PSA site may be JS-only (try again later)
            - Want to test? → Enable Demo Mode!
            """)

        st.markdown("")
        st.markdown("**Built for serious match preparation. Get started in the sidebar! →**")


if __name__ == "__main__":
    main()