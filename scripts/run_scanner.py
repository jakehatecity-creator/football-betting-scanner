#!/usr/bin/env python3
"""
Football Betting Analytics v3.0
Free scheduled scanner using Open Matchday CSV + football-data.co.uk odds CSVs.
No API key or third-party Python packages required.
"""
from __future__ import annotations
import csv, io, json, math, re, sys, time, os
from datetime import datetime, date, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlencode
from urllib.error import URLError, HTTPError

SCRIPT_DIR = Path(__file__).resolve().parent
# Works whether run_scanner.py is in the repository root or in /scripts.
ROOT = SCRIPT_DIR.parent if SCRIPT_DIR.name == "scripts" else SCRIPT_DIR
OUT = ROOT / "output"
OUT.mkdir(exist_ok=True)
SEASON = "2627"
BASE = "https://raw.githubusercontent.com/oladeeayo/open-matchday/master/data"
# football-data.co.uk current-season files; availability can lag their publishing schedule.
FD_BASE = f"https://www.football-data.co.uk/mmz4281/{SEASON}"
LEAGUES = [
    {"name":"Premier League","slug":"ENG_1_premier-league","fd":"E0"},
    {"name":"Bundesliga","slug":"GER_1_bundesliga","fd":"D1"},
    {"name":"La Liga","slug":"ESP_1_la-liga","fd":"SP1"},
    {"name":"Serie A","slug":"ITA_1_serie-a","fd":"I1"},
    {"name":"Ligue 1","slug":"FRA_1_ligue-1","fd":"F1"},
    {"name":"Eredivisie","slug":"NED_1_eredivisie","fd":"N1"},
    {"name":"Champions League","slug":"UEFA_1_champions-league","fd":None},
]
LOOKAHEAD_DAYS = 365
RECENT_N = 10
MIN_SAMPLE = 4
USER_AGENT = "FootballBettingAnalytics/3.1 (personal research; source attribution in README)"
API_FOOTBALL_BASE = "https://v3.football.api-sports.io"
API_ODDS_DAYS = 3
API_ODDS_MAX_PAGES_PER_DAY = 3  # free plan allows a maximum page value of 3


def fetch_text(url: str, timeout=30) -> str:
    req = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8-sig", errors="replace")

def read_csv_url(url: str):
    txt = fetch_text(url)
    return list(csv.DictReader(io.StringIO(txt)))

def num(row, *keys):
    for k in keys:
        v = row.get(k)
        if v is not None and str(v).strip() not in ("", "NA", "N/A", "null", "None"):
            try: return float(str(v).replace(",", "."))
            except ValueError: pass
    return None

def parse_date(s):
    if not s: return None
    s = str(s).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%y", "%d/%m/%Y", "%Y/%m/%d"):
        try: return datetime.strptime(s, fmt).date()
        except ValueError: pass
    return None

def norm(s):
    s = (s or "").lower().strip()
    s = re.sub(r"[^a-z0-9]+", "", s)
    aliases = {
        "manutd":"manchesterunited", "manchesterutd":"manchesterunited",
        "man city":"mancity", "mancity":"mancity",
        "ath madrid":"atleticomadrid", "atleticomadrid":"atleticomadrid",
        "parissg":"parissaintgermain", "psg":"parissaintgermain",
        "inter":"internazionale", "intermilan":"internazionale",
    }
    return aliases.get(s, s)

def poisson_probs(lam, max_goals=10):
    p = [math.exp(-lam)]
    for k in range(1, max_goals+1):
        p.append(p[-1] * lam / k)
    return p

def model_probs(lh, la):
    ph, pa = poisson_probs(lh), poisson_probs(la)
    p_home = p_draw = p_away = 0.0
    p_btts = 0.0
    for h, hp in enumerate(ph):
        for a, ap in enumerate(pa):
            p = hp * ap
            if h > a: p_home += p
            elif h == a: p_draw += p
            else: p_away += p
            if h > 0 and a > 0: p_btts += p
    # Independent Poisson total goals; P(total <= 2)
    lt = lh + la
    p0 = math.exp(-lt)
    p1 = p0 * lt
    p2 = p1 * lt / 2
    p_over = max(0.0, min(1.0, 1.0 - (p0+p1+p2)))
    return {
        "p_home":p_home, "p_draw":p_draw, "p_away":p_away,
        "p_over25":p_over, "p_under25":1-p_over, "p_btts_yes":p_btts
    }

def team_rates(results):
    # Store separate home and away observations, most recent first.
    teams = {}
    league_home, league_away = [], []
    for r in results:
        d = parse_date(r.get("date"))
        hg, ag = num(r,"ft_home"), num(r,"ft_away")
        if d is None or hg is None or ag is None: continue
        league_home.append(hg); league_away.append(ag)
        home, away = r.get("home","").strip(), r.get("away","").strip()
        if not home or not away: continue
        teams.setdefault(home, {"home":[],"away":[]})
        teams.setdefault(away, {"home":[],"away":[]})
        teams[home]["home"].append((d,hg,ag))
        teams[away]["away"].append((d,ag,hg))
    for t in teams.values():
        t["home"].sort(key=lambda x:x[0], reverse=True)
        t["away"].sort(key=lambda x:x[0], reverse=True)
    lhg = sum(league_home)/len(league_home) if league_home else 1.45
    lag = sum(league_away)/len(league_away) if league_away else 1.15
    return teams, lhg, lag

def shrunk_avg(rows, index, prior, n_prior=5):
    if not rows: return prior, 0
    recent = rows[:RECENT_N]
    raw = sum(x[index] for x in recent)/len(recent)
    n = len(recent)
    return (raw*n + prior*n_prior)/(n+n_prior), n

def make_team_profile(teams, league_home, league_away):
    prof = {}
    for team, vals in teams.items():
        hgf, nh = shrunk_avg(vals["home"],1,league_home)
        # vals home tuple (date, goals_for, goals_against)
        agf, na = shrunk_avg(vals["away"],1,league_away)
        # vals away tuple (date, goals_for, goals_against)
        # For a home team: home scoring rate and home conceding rate.
        home_conc, _ = shrunk_avg(vals["home"],2,league_away)
        # For an away team: away scoring rate and away conceding rate.
        away_conc, _ = shrunk_avg(vals["away"],2,league_home)
        prof[team] = {
            "home_gf":hgf, "home_ga":home_conc, "away_gf":agf, "away_ga":away_conc,
            "home_n":nh, "away_n":na
        }
    return prof

def find_profile(profiles, team):
    if team in profiles: return profiles[team]
    n = norm(team)
    for k,v in profiles.items():
        if norm(k)==n: return v
    return None

def get_odds(league_code):
    if not league_code: return []
    url = f"{FD_BASE}/{league_code}.csv"
    try: return read_csv_url(url)
    except Exception as e:
        print(f"[WARN] odds/results CSV unavailable for {league_code}: {e}")
        return []


def fetch_api_json(path: str, params: dict):
    key = os.getenv("API_FOOTBALL_KEY", "").strip()
    if not key:
        return None
    url = f"{API_FOOTBALL_BASE}/{path.lstrip('/')}?{urlencode(params)}"
    req = Request(url, headers={"x-apisports-key": key, "User-Agent": USER_AGENT})
    with urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8", errors="replace"))

def _market_odds_from_api(payload):
    """Return best available 1X2 and O/U 2.5 odds across returned bookmakers."""
    out = {"home":None, "draw":None, "away":None, "over25":None, "under25":None}
    for bookmaker in payload.get("bookmakers", []) or []:
        for bet in bookmaker.get("bets", []) or []:
            name = str(bet.get("name", "")).lower()
            for item in bet.get("values", []) or []:
                value = str(item.get("value", "")).lower().strip()
                odd = None
                try: odd = float(str(item.get("odd", "")).replace(",", "."))
                except (TypeError, ValueError): pass
                if not odd or odd <= 1: continue
                key = None
                if "match winner" in name or name in ("1x2", "fulltime result", "winner"):
                    if value in ("home", "1"): key = "home"
                    elif value in ("draw", "x"): key = "draw"
                    elif value in ("away", "2"): key = "away"
                if "over/under" in name or "goals over/under" in name or name in ("over under", "total goals"):
                    if value in ("over 2.5", "over 2.50", "over 2,5"): key = "over25"
                    elif value in ("under 2.5", "under 2.50", "under 2,5"): key = "under25"
                if key and (out[key] is None or odd > out[key]): out[key] = odd
    return out

def get_api_football_odds(today):
    """Fetch pre-match odds for the next 3 days; maximum page value is 3 on the free tier."""
    if not os.getenv("API_FOOTBALL_KEY", "").strip():
        print("[INFO] API_FOOTBALL_KEY is not set; using football-data.co.uk odds only.")
        return {}, {"enabled": False, "requests": 0, "matches_with_odds": 0, "error": "missing_secret"}
    index, requests_made, errors = {}, 0, []
    for offset in range(API_ODDS_DAYS):
        day = today + timedelta(days=offset)
        for page in range(1, API_ODDS_MAX_PAGES_PER_DAY + 1):
            try:
                data = fetch_api_json("odds", {"date": day.isoformat(), "page": page})
                requests_made += 1
                if not isinstance(data, dict): break
                if data.get("errors"):
                    errors.append(f"{day} page {page}: {json.dumps(data.get('errors'), ensure_ascii=False)}")
                    break
                for item in data.get("response", []) or []:
                    fixture = item.get("fixture", {}) or {}
                    teams = item.get("teams", {}) or {}
                    home = (teams.get("home", {}) or {}).get("name", "")
                    away = (teams.get("away", {}) or {}).get("name", "")
                    dt = fixture.get("date", "")
                    try: match_day = datetime.fromisoformat(dt.replace("Z", "+00:00")).date()
                    except Exception: match_day = day
                    if not home or not away: continue
                    odds = _market_odds_from_api(item)
                    k = (match_day, norm(home), norm(away))
                    if k not in index: index[k] = odds
                    else:
                        for market, odd in odds.items():
                            if odd is not None and (index[k].get(market) is None or odd > index[k][market]):
                                index[k][market] = odd
                paging = data.get("paging", {}) or {}
                total = int(paging.get("total", page) or page)
                if page >= total or not data.get("response"):
                    break
            except Exception as e:
                errors.append(f"{day} page {page}: {type(e).__name__}")
                break
    with_odds = sum(1 for v in index.values() if any(x is not None for x in v.values()))
    return index, {"enabled": True, "requests": requests_made, "matches_with_odds": with_odds, "errors": errors[:10]}

def odds_index(rows):
    out = {}
    for r in rows:
        d = parse_date(r.get("Date") or r.get("date"))
        h = r.get("HomeTeam") or r.get("home") or ""
        a = r.get("AwayTeam") or r.get("away") or ""
        if d and h and a:
            out[(d,norm(h),norm(a))] = r
    return out

def get_odd(row, *keys):
    v = num(row, *keys)
    return v if v and v > 1.0 else None

def fair_odds(prob):
    """No-margin decimal fair odds from model probability (1 / p)."""
    try:
        p = float(prob)
        return round(1.0 / p, 2) if 0 < p <= 1 else ""
    except (TypeError, ValueError, ZeroDivisionError):
        return ""

def ev(prob, odds):
    if prob is None or odds is None: return None
    return (prob*odds-1.0)*100.0

def pct(x):
    return round(x*100,2) if x is not None else ""

def build():
    today = datetime.now(timezone.utc).date()
    cutoff = today + timedelta(days=LOOKAHEAD_DAYS)
    scanner, all_results, metric_rows = [], [], []
    source_errors = []
    api_odds_index, api_odds_status = get_api_football_odds(today)
    for league in LEAGUES:
        slug, name = league["slug"], league["name"]
        try:
            results = read_csv_url(f"{BASE}/{slug}/results_{SEASON}.csv")
            fixtures = read_csv_url(f"{BASE}/{slug}/fixtures_{SEASON}.csv")
        except Exception as e:
            source_errors.append(f"{name}: {e}")
            print(f"[WARN] {name}: {e}")
            continue
        for r in results:
            r2 = dict(r); r2["competition"] = name
            all_results.append(r2)
        teams, lhg, lag = team_rates(results)
        profiles = make_team_profile(teams, lhg, lag)
        for team,p in profiles.items():
            metric_rows.append({
                "competition":name,"team":team,"home_matches_sample":p["home_n"],
                "away_matches_sample":p["away_n"],"home_gf_avg":round(p["home_gf"],3),
                "home_ga_avg":round(p["home_ga"],3),"away_gf_avg":round(p["away_gf"],3),
                "away_ga_avg":round(p["away_ga"],3),"league_home_goals_avg":round(lhg,3),
                "league_away_goals_avg":round(lag,3)
            })
        oi = odds_index(get_odds(league["fd"]))
        for f in fixtures:
            d = parse_date(f.get("date"))
            home, away = (f.get("home") or "").strip(), (f.get("away") or "").strip()
            if not d or not home or not away or d < today or d > cutoff: continue
            hp, ap = find_profile(profiles,home), find_profile(profiles,away)
            if hp and ap:
                # Attack x defence multipliers, with shrinkage in team profiles.
                lh = lhg * (hp["home_gf"]/max(lhg,0.2)) * (ap["away_ga"]/max(lhg,0.2))
                la = lag * (ap["away_gf"]/max(lag,0.2)) * (hp["home_ga"]/max(lag,0.2))
                lh = max(0.15,min(4.0,lh)); la = max(0.15,min(4.0,la))
                probs = model_probs(lh,la)
                samples = min(hp["home_n"],ap["away_n"])
            else:
                lh=la=None; probs={k:None for k in ["p_home","p_draw","p_away","p_over25","p_under25","p_btts_yes"]}
                samples=0
            od = oi.get((d,norm(home),norm(away)),{})
            api_od = api_odds_index.get((d,norm(home),norm(away)),{})
            # Prefer the best available API-Football quote; fall back to football-data.co.uk.
            odds_h = api_od.get("home") or get_odd(od,"AvgH","B365H","PSH")
            odds_d = api_od.get("draw") or get_odd(od,"AvgD","B365D","PSD")
            odds_a = api_od.get("away") or get_odd(od,"AvgA","B365A","PSA")
            odds_o = api_od.get("over25") or get_odd(od,"Avg>2.5","B365>2.5","P>2.5")
            odds_u = api_od.get("under25") or get_odd(od,"Avg<2.5","B365<2.5","P<2.5")
            odds_source = "API-Football" if any(api_od.get(k) is not None for k in api_od) else ("football-data.co.uk" if any([odds_h,odds_d,odds_a,odds_o,odds_u]) else "")
            market_rows = [
                ("Home Win",probs["p_home"],odds_h),("Draw",probs["p_draw"],odds_d),
                ("Away Win",probs["p_away"],odds_a),("Over 2.5",probs["p_over25"],odds_o),
                ("Under 2.5",probs["p_under25"],odds_u)
            ]
            best = max([(m,p,o,ev(p,o)) for m,p,o in market_rows if ev(p,o) is not None], key=lambda x:x[3], default=(None,None,None,None))
            best_market,best_prob,best_odds,best_ev = best
            quality = "LOW_SAMPLE" if samples < MIN_SAMPLE else ("NO_ODDS" if best_ev is None else "MODELLED")
            scanner.append({
                "match_date":d.isoformat(),"kickoff_time_source":f.get("time",""),
                "competition":name,"home_team":home,"away_team":away,
                "lambda_home":round(lh,3) if lh is not None else "",
                "lambda_away":round(la,3) if la is not None else "",
                "p_home_win_pct":pct(probs["p_home"]),"p_draw_pct":pct(probs["p_draw"]),
                "p_away_win_pct":pct(probs["p_away"]),"p_over25_pct":pct(probs["p_over25"]),
                "p_under25_pct":pct(probs["p_under25"]),"p_btts_yes_pct":pct(probs["p_btts_yes"]),
                "p_btts_no_pct":pct(1.0-probs["p_btts_yes"]) if probs["p_btts_yes"] is not None else "",
                "fair_odds_home":fair_odds(probs["p_home"]),
                "fair_odds_draw":fair_odds(probs["p_draw"]),
                "fair_odds_away":fair_odds(probs["p_away"]),
                "fair_odds_over25":fair_odds(probs["p_over25"]),
                "fair_odds_under25":fair_odds(probs["p_under25"]),
                "fair_odds_btts_yes":fair_odds(probs["p_btts_yes"]),
                "fair_odds_btts_no":fair_odds(1.0-probs["p_btts_yes"]) if probs["p_btts_yes"] is not None else "",
                "odds_home":odds_h or "","odds_draw":odds_d or "","odds_away":odds_a or "",
                "odds_over25":odds_o or "","odds_under25":odds_u or "",
                "odds_source":odds_source,
                "ev_home_pct":round(ev(probs["p_home"],odds_h),2) if ev(probs["p_home"],odds_h) is not None else "",
                "ev_draw_pct":round(ev(probs["p_draw"],odds_d),2) if ev(probs["p_draw"],odds_d) is not None else "",
                "ev_away_pct":round(ev(probs["p_away"],odds_a),2) if ev(probs["p_away"],odds_a) is not None else "",
                "ev_over25_pct":round(ev(probs["p_over25"],odds_o),2) if ev(probs["p_over25"],odds_o) is not None else "",
                "ev_under25_pct":round(ev(probs["p_under25"],odds_u),2) if ev(probs["p_under25"],odds_u) is not None else "",
                "best_available_market":best_market or "",
                "best_available_ev_pct":round(best_ev,2) if best_ev is not None else "",
                "best_available_probability_pct":pct(best_prob),
                "best_available_odds":best_odds or "",
                "sample_matches_min":samples,"data_quality":quality,
                "model_version":"Poisson-v1-goals-only","source":"open-matchday + API-Football + football-data.co.uk",
                "generated_utc":datetime.now(timezone.utc).isoformat(timespec="seconds")
            })
    scanner.sort(key=lambda r:(-(float(r["best_available_ev_pct"]) if r["best_available_ev_pct"] not in ("",None) else -999),r["match_date"],r["competition"]))
    write_csv(OUT/"upcoming_scanner.csv",scanner)
    write_csv(OUT/"team_metrics.csv",metric_rows)
    write_csv(OUT/"historical_results.csv",all_results)
    summary = {
        "generated_utc":datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "season":SEASON,"lookahead_days":LOOKAHEAD_DAYS,"competitions_configured":len(LEAGUES),
        "upcoming_matches_scanned":len(scanner),"team_profiles":len(metric_rows),
        "matches_with_odds":sum(1 for r in scanner if r["best_available_ev_pct"] not in ("",None)),
        "api_football_odds":api_odds_status,
        "low_sample_matches":sum(1 for r in scanner if r["data_quality"]=="LOW_SAMPLE"),
        "source_errors":source_errors,
        "limitations":["Open Matchday does not supply xG, injuries, lineups or odds.",
                       "API-Football pre-match odds are checked for the next 3 days, with page values capped at 3; coverage varies by fixture and bookmaker and by free-plan date access.",
                       "football-data.co.uk odds are used as a fallback where available.",
                       "EV is computed only where an actual odds quote was found; blank odds are not treated as zero.",
                       "Fair odds are calculated as 1 / model probability, with no bookmaker margin; available only for modelled markets.",
                       "Currently modelled fair-odds markets: 1X2, Over/Under 2.5 goals, BTTS Yes/No.",
                       "Model is a simple goals-only Poisson baseline, not a validated betting edge."]
    }
    (OUT/"run_status.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,ensure_ascii=False,indent=2))

def write_csv(path, rows):
    if not rows:
        path.write_text("",encoding="utf-8")
        return
    fields=[]
    for r in rows:
        for k in r:
            if k not in fields: fields.append(k)
    with path.open("w",newline="",encoding="utf-8-sig") as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore")
        w.writeheader(); w.writerows(rows)

if __name__=="__main__":
    build()
