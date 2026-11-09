# -*- coding: utf-8 -*-
"""Run with python -B check_row_edits.py; no PSSE or wx installation needed."""
from __future__ import print_function
import ast
import os
import sys
import types

wx = types.ModuleType('wx')
wx.grid = types.ModuleType('wx.grid')
sys.modules['wx'] = wx
sys.modules['wx.grid'] = wx.grid
queue = []
wx.CallAfter = lambda callback, *args: queue.append((callback, args))
wx.OK, wx.ICON_ERROR = 1, 2
errors = []
wx.MessageBox = lambda *args: errors.append(args)
for name in ('CELL_CHANGE', 'SELECT_CELL', 'EDITOR_SHOWN', 'EDITOR_HIDDEN'):
    setattr(wx.grid, 'EVT_GRID_' + name, name)
from row_edits import RowEdits, CellEvent, defer_row_refresh


def pump():
    while queue:
        callback, args = queue.pop(0)
        callback(*args)


class Event(CellEvent):
    def __init__(self, grid=None, row=0, col=0):
        CellEvent.__init__(self, grid, row, col)
        self.skipped = self.vetoed = False

    def Skip(self):
        self.skipped = True

    def Veto(self):
        self.vetoed = True


class Grid(object):
    def __init__(self):
        self.values = [['A', '1', '2'], ['B', '3', '4']]
        self.row = self.col = 0
        self.enabled = False
        self.focused = False
        self.bindings = {}

    def Bind(self, kind, callback):
        self.bindings[kind] = callback

    def Unbind(self, kind):
        return True

    def GetCellValue(self, row, col):
        return self.values[row][col]

    def SetCellValue(self, row, col, value):
        self.values[row][col] = value

    def GetNumberRows(self):
        return len(self.values)

    def IsCellEditControlEnabled(self):
        return self.enabled

    def SaveEditControlValue(self):
        # Emulate the early CELL_CHANGE ordering documented in gridSearch.py.
        if self.buffer != self.GetCellValue(self.row, self.col):
            self.bindings['CELL_CHANGE'](Event(self, self.row, self.col))
            self.SetCellValue(self.row, self.col, self.buffer)

    def DisableCellEditControl(self):
        event = Event(self, self.row, self.col)
        self.bindings['EDITOR_HIDDEN'](event)
        if not event.vetoed:
            self.enabled = False

    def GetCellEditor(self, row, col):
        return self

    def Reset(self):
        self.buffer = self.GetCellValue(self.row, self.col)

    def DecRef(self):
        pass

    def GetControl(self):
        return self

    def SetFocus(self):
        self.focused = True

    def SetGridCursor(self, row, col):
        self.navigate(row, col)

    def navigate(self, row, col):
        event = Event(self, row, col)
        self.bindings['SELECT_CELL'](event)
        if not event.vetoed:
            self.row, self.col = row, col
        pump()
        return event

    def edit(self, text):
        event = Event(self, self.row, self.col)
        self.bindings['EDITOR_SHOWN'](event)
        assert not event.vetoed
        self.enabled, self.buffer = True, text


navigation_key = 13


class Link(object):
    uk = 13

    def __init__(self, parent):
        self.parent = parent

    def on_selected_cell_grid_load(self, event):
        self.row, self.col = event.GetRow(), event.GetCol()
        self.old_id = event.GetEventObject().GetCellValue(self.row, 0)

    @defer_row_refresh
    def refresh(self):
        self.parent.actions.append('legacy-refresh')


class Frame(object):
    flagUpdate = 1
    flagPaste = 0

    def __init__(self):
        self.actions = []
        self.saved = []
        self.PowerFlowRefresh, self.m_tool0 = object(), object()
        self.link = Link(self)
        self.row_edits = RowEdits(self, self.finish)
        self.grid = Grid()
        self.row_edits.register(self.grid, 'load', self.link,
                                'navigation_key', (0,))
        self.grid.navigate(0, 1)

    def IsBeingDeleted(self):
        return False

    def on_selected_cell_grid_load(self, event):
        self.link.on_selected_cell_grid_load(event)

    def on_cell_change_grid_load(self, event):
        if self.flagUpdate:
            assert navigation_key == 0 and self.link.uk == 0
        row, col = self.link.row, self.link.col
        value = self.grid.GetCellValue(row, col)
        if value == 'invalid':
            raise ValueError('Invalid parameter')
        self.saved.append((self.link.old_id, col, value))
        self.link.refresh()

    def finish(self):
        self.actions.append('power-flow')
        return True


# Same-row edits are saved; the last active cell is included before solving.
frame = Frame()
frame.grid.edit('10')
frame.grid.navigate(0, 2)
assert frame.saved == [('A', 1, '10')] and not frame.actions
frame.grid.edit('20')
frame.grid.navigate(1, 1)
assert frame.saved == [('A', 1, '10'), ('A', 2, '20')]
assert frame.actions == ['power-flow']
assert navigation_key == 13 and frame.link.uk == 13
frame.grid.navigate(0, 1)
assert frame.actions == ['power-flow']  # unchanged row navigation

# Clicking away, switching tabs/grids, and hiding the editor keep its text.
frame = Frame()
frame.grid.edit('10')
for callback in (frame.row_edits.page_changing,
                 frame.row_edits.other_grid_selection,
                 frame.row_edits.editor_hidden):
    event = Event(frame.grid)
    callback(event)
    assert event.vetoed
other = Grid()
frame.row_edits.register(other, 'load', frame.link, 'navigation_key', (0,))
assert other.navigate(1, 1).vetoed
pump()
assert not frame.saved and not frame.actions and frame.grid.buffer == '10'

# Closing discards ONLY the active cell, keeping prior completed edits saved.
frame = Frame()
frame.grid.edit('10')
frame.grid.navigate(0, 2)
frame.grid.edit('99')
frame.row_edits.discard_active_cell()
pump()
assert frame.grid.values[0] == ['A', '10', '2']
assert frame.saved == [('A', 1, '10')] and not frame.actions
assert not frame.row_edits.refreshes

# A Power Flow button commits the only active edit and solves exactly once.
frame = Frame()
frame.grid.edit('10')
event = Event(frame.PowerFlowRefresh)
frame.row_edits.button(event)
pump()
assert frame.saved == [('A', 1, '10')]
assert frame.actions == ['power-flow'] and not event.skipped

# Other buttons perform their original action AFTER calculation.
frame = Frame()
frame.grid.edit('10')
event = Event(object())
frame.row_edits.button(event)
if event.skipped:
    frame.actions.append('save-or-export')
assert frame.actions == ['power-flow', 'save-or-export']

# A failed calculation keeps the pending row and blocks the outside action.
frame = Frame()
frame.grid.edit('10')
frame.row_edits.finish = lambda: False
event = Event(object())
frame.row_edits.button(event)
assert not event.skipped and frame.row_edits.dirty == (frame.grid, 0)
assert not frame.row_edits.busy

# IDs are captured before an edit, and subsequent cells use the new ID.
frame = Frame()
frame.grid.navigate(0, 0)
frame.grid.edit('Z')
frame.grid.navigate(0, 1)
frame.grid.edit('10')
frame.grid.navigate(0, 2)
assert frame.saved == [('A', 0, 'Z'), ('Z', 1, '10')]

# A refresh can reorder rows; navigation follows the destination element.
frame = Frame()
def reorder():
    frame.actions.append('power-flow')
    frame.grid.values.reverse()
    return True
frame.row_edits.finish = reorder
frame.grid.edit('10')
frame.grid.navigate(1, 1)
assert frame.grid.row == 0 and frame.grid.values[0][0] == 'B'
assert frame.actions == ['power-flow']

# Normal navigation must not scan thousands of unchanged grid rows.
frame = Frame()
frame.grid.values += [['extra-' + str(i), '1', '2'] for i in range(11000)]
reads = []
get_value = frame.grid.GetCellValue
def counted_value(row, col):
    reads.append((row, col))
    return get_value(row, col)
frame.grid.GetCellValue = counted_value
frame.grid.edit('10')
frame.grid.navigate(1, 1)
assert len(reads) < 30, len(reads)

# An unchanged edit and rejected edit do not calculate.
frame = Frame()
frame.grid.edit('1')
frame.grid.navigate(1, 1)
assert not frame.saved and not frame.actions
frame.grid.edit('invalid')
assert frame.grid.navigate(0, 1).vetoed
assert not frame.saved and not frame.actions and errors
assert frame.grid.values[1][1] == '3'

# Update Later continues through its original handler and refresh behavior.
frame = Frame()
frame.flagUpdate = 0
frame.grid.SetCellValue(0, 1, '10')
frame.row_edits.cell_changed(frame.grid, Event(frame.grid, 0, 1))
assert frame.saved == [('A', 1, '10')]
assert frame.actions == ['legacy-refresh'] and frame.row_edits.dirty is None

# Clipboard cells use the same per-row calculation boundary.
frame = Frame()
frame.flagPaste = 1
assert frame.row_edits.write_cell(frame.grid, 0, 1, '10')
assert frame.row_edits.write_cell(frame.grid, 0, 2, '20')
assert frame.saved == [('A', 1, '10'), ('A', 2, '20')]
assert not frame.actions
assert frame.row_edits.write_cell(frame.grid, 1, 1, '30')
assert frame.actions == ['power-flow']
frame.flagPaste = 0
frame.grid.navigate(0, 1)
assert frame.actions == ['power-flow', 'power-flow']

# Check the real frame's synchronized finish path without importing PSSE.
root = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(root, 'Tool_V3_Fcn.py'), 'rb') as source:
    tree = ast.parse(source.read())
frame_class = next(node for node in tree.body
                   if isinstance(node, ast.ClassDef) and node.name == 'CustomMyframe1')
init = next(node for node in frame_class.body
            if isinstance(node, ast.FunctionDef) and node.name == '__init__')
registration = next(node for node in init.body if isinstance(node, ast.For))
assert [ast.literal_eval(row.elts[1]) for row in registration.iter.elts] == [
    'area', 'zone', 'search', 'bus', 'source', 'load', 'shunt', '2wind',
    '3wind', 'dyn']
for filename, function in (
        ('gridArea.py', 'UpdateGridAreaFcn'),
        ('gridZone.py', 'UpdateGridZoneFcn'),
        ('gridSearch.py', 'onUpdateBus'),
        ('ConnectDataBase.py', 'UpdatedBranchData'),
        ('sourcePage.py', 'onUpdateGridSource'),
        ('loadPage.py', 'UpdatedLoadPage'),
        ('shuntPage.py', 'UpdateShuntPage'),
        ('twoWindPage.py', 'Update2WindPage'),
        ('threeWindPage.py', 'Update3WindPage')):
    with open(os.path.join(root, filename), 'rb') as source:
        controller = ast.parse(source.read())
    method = next(node for node in ast.walk(controller)
                  if isinstance(node, ast.FunctionDef) and node.name == function)
    assert any(isinstance(node, ast.Name) and node.id == 'defer_row_refresh'
               for node in method.decorator_list), filename
finish = next(node for node in frame_class.body
              if isinstance(node, ast.FunctionDef) and node.name == 'Finish_Row_Edits')
module = ast.parse('')
module.body = [finish]
namespace = {'PATH': 'active', 'PATHFILE': ['active', 'other'],
             '_DeferredEvent': Event, 'wx': wx}
exec(compile(module, '<Finish_Row_Edits>', 'exec'), namespace)
class Dashboard(object):
    flagSynch = 1
    flagUpdate = 1
    flagPaste = 0
    PathFile = ['active', 'other']
    def __init__(self):
        self.calls = []
        self.gridSearch, self.gridDyn = object(), object()
        self.Calculation_Link = self.gridSearchLink = self
        self.row_edits = RowEdits(
            self, lambda: namespace['Finish_Row_Edits'](self))
        self.row_edits.dirty = (self.gridDyn, 0)
    def Power_Flow_Once_Cal_Fcn(self, event, path):
        self.calls.append(('solve', path))
        return True
    def UpdatedData(self, event, index, path, run_power_flow, refresh_targets=None):
        assert not run_power_flow
        assert refresh_targets == set(), 'Row completion must not refresh everything'
        self.calls.append(('summary', path))
    def onUpdateBus(self, event, index, path):
        self.calls.append(('bus', path))
    def busNumberEnter_Fcn(self, event):
        self.calls.append(('connections', event.GetCol()))
dashboard = Dashboard()
assert namespace['Finish_Row_Edits'](dashboard)
assert dashboard.calls == [('solve', 'other'), ('summary', 'other'),
                           ('solve', 'active'), ('summary', 'active')]
dashboard = Dashboard()
dashboard.row_edits.dirty = (dashboard.gridSearch, 0)
assert namespace['Finish_Row_Edits'](dashboard)
assert dashboard.calls == [('solve', 'other'), ('bus', 'other'),
                           ('solve', 'active'), ('bus', 'active')]

# Replay the real connected-element refresh once, not the dashboard refresh.
with open(os.path.join(root, 'ConnectDataBase.py'), 'rb') as source:
    tree = ast.parse(source.read())
refresh = next(node for node in ast.walk(tree)
               if isinstance(node, ast.FunctionDef) and node.name == 'UpdatedBranchData')
refresh.decorator_list = []
module.body = [refresh]
connected_namespace = {}
exec(compile(module, '<UpdatedBranchData>', 'exec'), connected_namespace)
class Connections(object):
    PathFile = ['active', 'other']
    UpdatedBranchData = defer_row_refresh(connected_namespace['UpdatedBranchData'])
    def __init__(self, parent):
        self.parent = parent
    def onUpdateBranch(self, event, index, path):
        self.parent.calls.append(('solve-and-file-summary', path))
dashboard = Dashboard()
connections = Connections(dashboard)
dashboard.row_edits.dirty = (object(), 0)
dashboard.row_edits.applying = True
connections.UpdatedBranchData(Event(None, 0, 1))
connections.UpdatedBranchData(Event(None, 0, 5))
dashboard.row_edits.applying = False
assert not dashboard.calls and len(dashboard.row_edits.refreshes) == 1
assert dashboard.row_edits.flush()
assert dashboard.calls == [('solve-and-file-summary', 'active'),
                           ('solve-and-file-summary', 'other'), ('connections', 5)]
assert not dashboard.row_edits.refreshes and dashboard.row_edits.dirty is None

# Repeated edits preserve one original refresh for each synchronized case.
class ScopedRefresh(object):
    def __init__(self, parent):
        self.parent = parent
    @defer_row_refresh
    def refresh(self, event, index, path):
        self.parent.calls.append((path, event.GetCol()))
dashboard = Dashboard()
scoped = ScopedRefresh(dashboard)
dashboard.row_edits.dirty = (object(), 0)
dashboard.row_edits.applying = True
for col in (1, 5):
    for index, path in enumerate(dashboard.PathFile):
        scoped.refresh(Event(None, 0, col), index, path)
dashboard.row_edits.applying = False
assert len(dashboard.row_edits.refreshes) == 2 and not dashboard.calls
assert dashboard.row_edits.flush()
assert dashboard.calls == [('active', 5), ('other', 5)]
print('Row editing checks passed (no PSSE case opened or changed).')
