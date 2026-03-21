import demoparser2
from demoparser2 import DemoParser
import pandas as pd

def load_demo(demo_path):
    return demoparser2.DemoParser(demo_path)

def get_rounds(parser):
    events = parser.list_game_events()
    round_count = len(parser.parse_event("round_freeze_end"))
    round_starts = parser.parse_event("round_freeze_end")
    round_ends = parser.parse_event("round_officially_ended").drop_duplicates(subset="tick", keep="first")

    rounds = []
    for round in range(1, round_count + 1):
        print(round)
        rounds.append({
            "round": round,
            "round_start": int(round_starts.iloc[round - 1]["tick"]),
            "round_end": int(round_ends.iloc[round - 1]["tick"]),
            "winning_team": None
        })

    round_ended_ticks = []
    for round in rounds:
        round_ended_ticks.append(round["round_end"])

    winner_rounds = parser.parse_ticks(["CCSGameRulesProxy.CCSGameRules.m_iRoundEndWinnerTeam"], ticks=round_ended_ticks)["CCSGameRulesProxy.CCSGameRules.m_iRoundEndWinnerTeam"].unique()[1]
    print(winner_rounds)

    for round in rounds:
        round["winning_team"] = parser.parse_ticks(["CCSGameRulesProxy.CCSGameRules.m_iRoundEndWinnerTeam"], ticks=[round["round_end"]])["CCSGameRulesProxy.CCSGameRules.m_iRoundEndWinnerTeam"]
    return rounds

print(get_rounds(load_demo("spirit-vs-3dmax-m1-nuke.dem")))

#"spirit-vs-3dmax-m1-nuke.dem"
