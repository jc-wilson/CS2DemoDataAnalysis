import demoparser2
from demoparser2 import DemoParser
import pandas as pd

def load_demo(demo_path):
    return demoparser2.DemoParser(demo_path)

def get_rounds(parser):
    events = parser.list_game_events()
    print(events)
    round_count = len(parser.parse_event("round_freeze_end"))
    round_starts = parser.parse_event("round_freeze_end")
    round_ends = parser.parse_event("round_officially_ended").drop_duplicates(subset="tick", keep="first")
    final_round = parser.parse_event("cs_win_panel_match")
    print(final_round)

    rounds = []
    for round in range(1, round_count + 1):
        print(round)
        if (round - 1) < len(round_ends):
            rounds.append({
                "round": round,
                "round_start": int(round_starts.iloc[round - 1]["tick"]),
                "round_end": int(round_ends.iloc[round - 1]["tick"]),
                "winning_team": None
            })
        else:
            rounds.append({
                "round": round,
                "round_start": int(round_starts.iloc[round - 1]["tick"]),
                "round_end": int(final_round.iloc[0]["tick"]),
                "winning_team": None
            })

    round_ended_ticks = []
    for round in rounds:
        round_ended_ticks.append(round["round_end"])

    winner_rounds = parser.parse_ticks(["CCSGameRulesProxy.CCSGameRules.m_iRoundEndWinnerTeam"], ticks=round_ended_ticks)["CCSGameRulesProxy.CCSGameRules.m_iRoundEndWinnerTeam"].iloc[0]
    print(winner_rounds)

    for round in rounds:
        round["winning_team"] = int(parser.parse_ticks(["CCSGameRulesProxy.CCSGameRules.m_iRoundEndWinnerTeam"], ticks=[round["round_end"]])["CCSGameRulesProxy.CCSGameRules.m_iRoundEndWinnerTeam"].iloc[0])

    team = parser.parse_ticks(
        ["name", "team_num", "team_name"],
        ticks=[rounds[0]["round_start"]]
    )

    print(team)
    for index in range(0, 12):
        if team.iloc[index]["name"] == "donk":
            is_spirit = team.iloc[index]["team_num"]
            break

    for round in rounds:
        if round["winning_team"] == is_spirit:
            round["winning_team"] = "Spirit"
        else:
            round["winning_team"] = "3DMAX"

    return rounds



print(get_rounds(load_demo("spirit-vs-3dmax-m1-nuke.dem")))

#"spirit-vs-3dmax-m1-nuke.dem"
