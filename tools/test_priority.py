import unittest
import numpy as np
from priority import evaluate

def features(values, drop=None):
    return {"slopes":None if values is None else np.asarray(values,dtype=float),
            "deletion":None if values is None else np.asarray(drop or values,dtype=float)}

class PriorityRules(unittest.TestCase):
    def test_cluster_requires_neighbor_with_same_direction(self):
        case={(0,0):features([-12,-11,-14,-13]),(1,0):features([-11,-12,-14,-13]),
              (0,1):features([13,12,11,15]),(4,4):features([11,10,12,14])}
        flags, groups = evaluate(case,5,10)
        self.assertEqual(len(groups),2)
        self.assertEqual(flags[0,0][0],"survey")
        self.assertEqual(flags[0,1][0],"watch")
        self.assertEqual(flags[4,4][0],"watch")

    def test_missing_conflicting_and_weak_are_distinct(self):
        case={(0,0):features(None),(1,0):features([6,-8,8,6]),(4,4):features([-3,1,2,3]),
              (5,5):features([6,4,7,9])}
        flags,_ = evaluate(case,5,10)
        self.assertEqual(flags[0,0][:2],("insufficient","limited"))
        self.assertEqual(flags[1,0][:2],("insufficient","conflicting"))
        self.assertEqual(flags[4,4][:2],("low","consistent"))
        self.assertEqual(flags[5,5][:2],("insufficient","conflicting"))

    def test_temporal_support_is_required_for_survey(self):
        case={(0,0):features([12,11,13,12],[4,6,5,8]),(1,0):features([11,12,14,13])}
        flags,groups=evaluate(case,5,10)
        self.assertFalse(groups)
        self.assertEqual(flags[0,0][2],"epoch_sensitivity")

if __name__=="__main__":
    unittest.main()
