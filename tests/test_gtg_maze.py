"""Current keys pay only unopened doors on the actual route to each chest."""
import sys
from pathlib import Path
from types import SimpleNamespace
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'client'))
from ootrr_triforce import gtg_maze as maze


class SavedMaze:
    def __init__(self, keys=0, opened=(), shortcut=False):
        self.flags={maze.KEY_COUNTER:keys,maze.SHORTCUT:int(shortcut)}
        for index,(_,_,actor) in enumerate(maze.DOORS):
            self.flags['IsChainLockDoorOpen.'+str(actor)]=int(index in opened)
    def has(self,name): return name in self.flags
    def val(self,name): return self.flags.get(name,0)
    def count(self,name):
        assert name==maze.KEY_COUNTER,'Historical receipts must not replace door state'
        return self.val(name)


class MazeTests(unittest.TestCase):
    def test_one_more_key_reaches_the_first_chest_after_the_entry_lock(self):
        state=maze.access(SavedMaze(keys=1,opened=(0,)))
        self.assertTrue(state['Gerudo Training Ground Maze Path First Chest']['reachable'])
        self.assertEqual(state['Gerudo Training Ground Maze Path First Chest']['maximum_keys'],1)
        self.assertFalse(state['Gerudo Training Ground Maze Path Second Chest']['reachable'])
        after=maze.access(SavedMaze(keys=0,opened=(0,1)))
        self.assertTrue(after['Gerudo Training Ground Maze Path First Chest']['reachable'])

    def test_opening_the_right_branch_does_not_count_as_opening_the_left_branch(self):
        state=maze.access(SavedMaze(keys=0,opened=(0,7,8)))
        self.assertFalse(state['Gerudo Training Ground Maze Path First Chest']['reachable'])
        self.assertEqual(state['Gerudo Training Ground Maze Path First Chest']['maximum_keys'],1)

    def test_all_known_door_patterns_and_key_budgets_match_both_routes(self):
        for mask in range(1<<len(maze.DOORS)):
            opened={i for i in range(len(maze.DOORS)) if mask&(1<<i)}
            for shortcut in (False,True):
                for keys in range(10):
                    result=maze.access(SavedMaze(keys,opened,shortcut))
                    for name,(position,_) in maze.CHESTS.items():
                        forward=sum(i not in opened for i in range(position))
                        backward=sum(i not in opened for i in range(position,7))
                        expected=min(forward,backward) if shortcut else forward
                        self.assertEqual(result[name]['maximum_keys'],expected,(mask,shortcut,name))
                        self.assertEqual(result[name]['reachable'],expected<=keys,(mask,shortcut,keys,name))

    def test_unknown_door_state_is_inspectable_until_keys_guarantee_the_path(self):
        saved=SavedMaze(keys=0,opened=(0,))
        del saved.flags['IsChainLockDoorOpen.'+str(maze.DOORS[1][2])]
        first='Gerudo Training Ground Maze Path First Chest'
        self.assertIsNone(maze.access(saved)[first]['reachable'])
        saved.flags[maze.KEY_COUNTER]=1
        self.assertTrue(maze.access(saved)[first]['reachable'])
        saved=SavedMaze()
        del saved.flags[maze.SHORTCUT]
        self.assertIsNone(maze.access(saved)['Gerudo Training Ground Maze Path Final Chest']['reachable'])

    def test_only_the_known_maze_thresholds_are_replaced(self):
        names=list(maze.CHESTS)
        world=SimpleNamespace(item_ix={'Small Key (Gerudo Training Ground)':0},loc_name=names+['Other Chest'],
            region_name=['Gerudo Training Ground Lobby'],loc_region=[0]*5,
            loc_rule=[['h',0,maze.CHESTS[n][1]] for n in names]+[['h',0,8]])
        changed=maze.apply(world,SavedMaze(keys=1,opened=(0,)))
        self.assertEqual(len(changed),4)
        self.assertEqual(world.loc_rule[0],['and',[True,['ageis','adult']]])
        self.assertEqual(world.loc_rule[-1],['h',0,8])


if __name__=='__main__':unittest.main()
