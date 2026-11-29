import tkinter as tk
import unittest
from contextlib import ExitStack
from unittest.mock import patch
from youtube_uploader_gui import BroadcastGUI

class StudioTests(unittest.TestCase):
 def setUp(self):
  self.root=tk.Tk();self.root.withdraw();self.addCleanup(self.root.destroy)
  self.addCleanup(self.root.update_idletasks)
  self.stack=ExitStack();self.addCleanup(self.stack.close)
  for name in ('initialize_backend','process_logs'):
   self.stack.enter_context(patch.object(BroadcastGUI,name,lambda self:None))
 def test_pages_themes_preserve_operational_values(self):
  app=BroadcastGUI(self.root)
  names=('source_var','excel_var','tracking_mode','interval_var','min_hours_var','max_hours_var','random_minutes_var','phase_mode')
  before={n:getattr(app,n).get() for n in names}
  for theme in ('Matte','Lime','Crimson'):
   app.studio_theme.set(theme);app.apply_studio_theme()
   for _,content in app.studio_pages.values():self.assertEqual(content.cget('bg'),app.bg)
   for page in app.studio_pages:app.show_studio_page(page)
  self.assertEqual(before,{n:getattr(app,n).get() for n in names})
  for n in ('tree','log_text','creds_entry','sheets_entry','niche_filter_box','niche_settings_box'):self.assertTrue(getattr(app,n).winfo_exists())
  self.root.update_idletasks()
  self.assertEqual(app.btn_start.winfo_manager(),'place')
 def test_compact_two_column_layout(self):
  app=BroadcastGUI(self.root)
  self.root.deiconify()
  app.show_studio_page('Libraries')
  host=app.studio_section_hosts['Libraries']
  for width,expected in ((1700,2),(820,1)):
   self.root.geometry(f'{width}x900')
   for _ in range(5):self.root.update_idletasks();self.root.update()
   cards=[w for w in host.winfo_children() if w.winfo_class()=='Labelframe' and w.cget('text')!='Niche library settings']
   self.assertEqual(len(cards),2)
   self.assertEqual(len({int(w.grid_info()['column']) for w in cards}),expected)
  for button in (app.btn_start,app.btn_stop):
   self.assertFalse(int(button.master.grid_columnconfigure(0)['weight']))
   self.assertLess(button.winfo_reqwidth(),300)

 def test_original_button_callbacks(self):
  names=('start_automation','stop_automation','process_selected_channels','save_interval','save_time_filter','save_schedule_gap','save_settings','add_new_channel','edit_channel','delete_channel','reauthenticate_channel','refresh_all_data','save_shared_folder','sync_library_only','include_existing','browse_excel','browse_folder','create_niche','toggle_live_monitor','manual_check_selected','save_tracking','save_niche_settings')
  mocks={n:self.stack.enter_context(patch.object(BroadcastGUI,n)) for n in names}
  app=BroadcastGUI(self.root)
  def descendants(w):
   for child in w.winfo_children():
    yield child
    yield from descendants(child)
  widgets=list(descendants(self.root))
  # Invoke only buttons whose callback is under test; no native dialogs or IO.
  labels={'start_automation':'Start Automation','stop_automation':'Stop Automation','process_selected_channels':'Process Selected','save_settings':'Save Settings','add_new_channel':'Add New Channel','edit_channel':'Edit','delete_channel':'Delete','reauthenticate_channel':'Re-authenticate','refresh_all_data':'Refresh Stats','save_shared_folder':'Save folder','sync_library_only':'Sync Videos','include_existing':'Include existing'}
  for method,label in labels.items():
   matches=[w for w in widgets if w.winfo_class()=='Button' and label in str(w.cget('text'))]
   self.assertTrue(matches,method)
   matches[0].configure(state='normal');matches[0].invoke()
   self.assertGreaterEqual(mocks[method].call_count,1,method)

if __name__=='__main__':unittest.main()
