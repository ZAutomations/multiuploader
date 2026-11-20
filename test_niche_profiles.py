import tempfile,unittest
from pathlib import Path
from niche_profiles import NicheMixin
class V:
 def __init__(self,v):self.v=v
 def get(self):return self.v
class Tests(unittest.TestCase):
 def test_separate_jobs_and_history(self):
  with tempfile.TemporaryDirectory() as d:
   a=NicheMixin();a.save_niche_settings=lambda:None
   a.niches={k:dict(name=k,source=str(Path(d)/k),excel_path=str(Path(d)/(k+'.xlsx')),tracking_mode='excel') for k in ('default','science')}
   for p in a.niches.values():Path(p['source']).mkdir()
   jobs=a.niche_jobs({'c1':{'niche_id':'default'},'c2':{'niche_id':'science'}},{'delay':0})
   self.assertEqual(len(jobs),2);self.assertNotEqual(jobs[0]['state_file'],jobs[1]['state_file']);self.assertNotEqual(jobs[0]['excel_path'],jobs[1]['excel_path'])
   self.assertEqual(set(jobs[0]['channels']),{'c1'});self.assertEqual(set(jobs[1]['channels']),{'c2'})
   a.niches['science']['excel_path']=a.niches['default']['excel_path']
   with self.assertRaises(ValueError):a.niche_jobs({'c1':{'niche_id':'default'},'c2':{'niche_id':'science'}},{})
 def test_filter(self):
  a=NicheMixin();a.niches={'x':{'name':'Science'},'y':{'name':'Stories'}};a.channels_config={'1':{'niche_id':'x'},'2':{'niche_id':'y'}};a.niche_filter=V('Science')
  self.assertEqual(set(a.visible_channels()),{'1'});a.niche_filter=V('All niches');self.assertEqual(len(a.visible_channels()),2)
if __name__=='__main__':unittest.main()

