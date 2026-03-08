import demoparser2
from demoparser2 import DemoParser
import pandas as pd

demo_path = "spirit-vs-3dmax-m1-nuke.dem"
parser = demoparser2.DemoParser(demo_path)

event_names = parser.list_game_events()

kills_df = parser.parse_event("player_death")

print(kills_df.columns)

shiro_kills = kills_df[kills_df['attacker_name'] == 'SH1R0']
shiro_flash_assisted_kills = shiro_kills[shiro_kills['assistedflash'] == True]

donk_kills = kills_df[kills_df['attacker_name'] == 'donk']
donk_flash_assisted_kills = donk_kills[donk_kills['assistedflash'] == True]
print(donk_kills['dmg_armor'])
donk_damage_per_kill = sum(donk_kills[donk_kills['dmg_health']])
print(len(donk_kills))
print(len(donk_flash_assisted_kills))
print(donk_damage_per_kill)
print("------------------------------")
print(len(shiro_kills))
print(len(shiro_flash_assisted_kills))