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

    rounds = []
    for round in range(1, round_count + 1):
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

    for round in rounds:
        round["winning_team"] = int(parser.parse_ticks(["CCSGameRulesProxy.CCSGameRules.m_iRoundEndWinnerTeam"], ticks=[round["round_end"]])["CCSGameRulesProxy.CCSGameRules.m_iRoundEndWinnerTeam"].iloc[0])

    team = parser.parse_ticks(
        ["name", "team_num", "team_name"],
        ticks=[rounds[0]["round_start"]]
    )

    for index in range(0, 12):
        if team.iloc[index]["name"] == "donk":
            is_spirit = team.iloc[index]["team_num"]
            break

    for round in rounds:
        if round["winning_team"] == is_spirit:
            round["winning_team"] = "Spirit"
        else:
            round["winning_team"] = "Opponent"

    return [rounds, parser]

def donk_kills(rp):
    rounds = rp[0]
    parser = rp[1]

    kills = parser.parse_event("player_death")
    donk_kill = []
    donk_death = []
    for kill in range(0, len(kills)):
        if kills.iloc[kill]["attacker_name"] == "donk":
            donk_kill.append(kills.iloc[kill]["tick"])
        elif kills.iloc[kill]["user_name"] == "donk":
            donk_death.append(kills.iloc[kill]["tick"])

    round_win_kd = [0, 0]
    round_loss_kd = [0, 0]
    for round in rounds:
        for kill in donk_kill:
            if round["round_start"] < kill < round["round_end"] and round["winning_team"] == "Spirit":
                round_win_kd[0] += 1
            elif round["round_start"] < kill < round["round_end"] and round["winning_team"] != "Spirit":
                round_loss_kd[0] += 1
        for death in donk_death:
            if round["round_start"] < death < round["round_end"] and round["winning_team"] == "Spirit":
                round_win_kd[1] += 1
            elif round["round_start"] < death < round["round_end"] and round["winning_team"] != "Spirit":
                round_loss_kd[1] += 1
    round_win_kd = f"Round Win K/D: {round_win_kd[0]}/{round_win_kd[1]} = {round_win_kd[0]/round_win_kd[1]}"
    round_loss_kd = f"Round Loss K/D: {round_loss_kd[0]}/{round_loss_kd[1]} = {round_loss_kd[0] / round_loss_kd[1]}"
    return [round_win_kd, round_loss_kd]



print(donk_kills(get_rounds(load_demo("spirit-vs-3dmax-m1-nuke.dem"))))

#"spirit-vs-3dmax-m1-nuke.dem"
