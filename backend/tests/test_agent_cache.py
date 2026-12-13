import unittest
from agent_runtime import public_goal_key,public_goal_contracts,rewrite_graph
class AgentCacheTest(unittest.TestCase):
    def test_key_and_output_exclude_private_state(self):
        a={"run_id":"a","prepared":{"shortcut_ids":["detailed","highlight_results"],"model_input":"private A"}}
        b={"run_id":"b","prepared":{"shortcut_ids":["highlight_results","detailed"],"model_input":"private B"}}
        self.assertEqual(public_goal_key(a),public_goal_key(b))
        self.assertNotIn(b"private",public_goal_key(a))
        self.assertEqual(public_goal_contracts(a),public_goal_contracts(b))
    def test_graph_uses_components(self):
        graph=rewrite_graph()
        self.assertIsNotNone(graph.checkpointer)
        self.assertIsNotNone(graph.cache)
        self.assertIn("goal_contracts",graph.get_graph().nodes)
