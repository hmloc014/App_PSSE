# -*- coding: utf-8 -*-
"""Row-scoped automatic calculation for the Python 2.7/wx dashboard."""
import functools
from collections import OrderedDict

import wx
import wx.grid


def defer_row_refresh(function):
    @functools.wraps(function)
    def refresh(controller, *args, **kwargs):
        edits = getattr(controller.parent, 'row_edits', None)
        if edits is None or not edits.applying:
            return function(controller, *args, **kwargs)
        # Replace repeated cell refreshes, retaining each synchronized case.
        edits.refreshes[(controller, function, args[1:])] = (
            lambda: function(controller, *args, **kwargs))
    return refresh


class CellEvent(object):
    def __init__(self, grid, row, col):
        self.grid, self.row, self.col = grid, row, col

    def GetEventObject(self):
        return self.grid

    def GetRow(self):
        return self.row

    def GetCol(self):
        return self.col

    def Skip(self):
        pass


class RowEdits(object):
    def __init__(self, frame, finish):
        self.frame, self.finish = frame, finish
        self.grids = {}
        self.selected = {}
        self.editing = self.pending = self.dirty = None
        self.applying = self.busy = self.allow_commit = self.closing = False
        self.handlers = []
        self.refreshes = OrderedDict()

    def enabled(self):
        return self.frame.flagUpdate == 1 and not self.closing

    def register(self, grid, suffix, link, key, identity):
        changed = getattr(self.frame, 'on_cell_change_grid_' + suffix)
        selected = getattr(self.frame, 'on_selected_cell_grid_' + suffix)
        snapshot = getattr(link, 'on_selected_cell_grid_' + suffix)
        self.grids[grid] = (changed, selected, snapshot, link, key, identity)
        grid.Unbind(wx.grid.EVT_GRID_CELL_CHANGE)
        grid.Unbind(wx.grid.EVT_GRID_SELECT_CELL)
        grid.Bind(wx.grid.EVT_GRID_CELL_CHANGE,
                  lambda event: self.cell_changed(grid, event))
        grid.Bind(wx.grid.EVT_GRID_SELECT_CELL,
                  lambda event: self.select(grid, event))
        grid.Bind(wx.grid.EVT_GRID_EDITOR_SHOWN,
                  lambda event: self.editor_shown(grid, event))
        grid.Bind(wx.grid.EVT_GRID_EDITOR_HIDDEN, self.editor_hidden)

    def install(self):
        # Pushed handlers run before the existing button handlers.
        def visit(window):
            if isinstance(window, (wx.Button, wx.BitmapButton,
                                   wx.ToggleButton, wx.RadioButton)):
                handler = wx.EvtHandler()
                handler.Bind(wx.EVT_BUTTON, self.button)
                handler.Bind(wx.EVT_TOGGLEBUTTON, self.button)
                handler.Bind(wx.EVT_RADIOBUTTON, self.button)
                window.PushEventHandler(handler)
                self.handlers.append((window, handler))
            if isinstance(window, wx.grid.Grid) and window not in self.grids:
                window.Bind(wx.grid.EVT_GRID_SELECT_CELL,
                            self.other_grid_selection)
            for child in window.GetChildren():
                visit(child)
        visit(self.frame)
        self.frame.Bind(wx.EVT_CHILD_FOCUS, self.focus_changed)
        for book in (self.frame.m_notebook2, self.frame.m_notebook3):
            book.Bind(wx.EVT_NOTEBOOK_PAGE_CHANGING, self.page_changing)

    def active(self):
        return self.editing or self.pending or self.dirty

    def focus(self):
        active = self.active()
        if self.closing or not active or self.frame.IsBeingDeleted():
            return
        grid = active[0]
        grid.SetFocus()
        if self.editing and grid.IsCellEditControlEnabled():
            editor = grid.GetCellEditor(self.editing[1], self.editing[2])
            try:
                control = editor.GetControl()
                if control:
                    control.SetFocus()
            finally:
                editor.DecRef()

    def editor_shown(self, grid, event):
        if self.enabled() and not self.busy:
            active = self.active()
            if active and active[0] is not grid:
                event.Veto()
                wx.CallAfter(self.focus)
                return
            row, col = event.GetRow(), event.GetCol()
            self.grids[grid][1](CellEvent(grid, row, col))
            self.editing = (grid, row, col, grid.GetCellValue(row, col))
        event.Skip()

    def editor_hidden(self, event):
        if self.enabled() and self.editing and not self.allow_commit:
            event.Veto()
            wx.CallAfter(self.focus)
        else:
            event.Skip()

    def cell_changed(self, grid, event):
        if self.closing or self.busy or self.applying:
            return
        if not self.enabled() or self.frame.flagPaste:
            return self.grids[grid][0](event)
        cell = self.editing or self.selected.get(grid)
        if cell is not None and cell[0] is grid:
            self.pending = cell
            # Classic wx may raise CELL_CHANGE before applying the editor value.
            wx.CallAfter(self.apply_pending)

    def apply_pending(self):
        if self.closing or self.applying or self.pending is None:
            return True
        grid, row, col, old = self.pending
        self.pending = None
        value = grid.GetCellValue(row, col)
        if value == old:
            return True
        changed, selected, snapshot, link, key, identity = self.grids[grid]
        method = getattr(changed, '__func__', None)
        if method is None:
            method = changed.im_func
        namespace = getattr(method, '__globals__', None)
        if namespace is None:
            namespace = method.func_globals
        previous_key = namespace.get(key, 0)
        previous_uk = link.uk
        self.applying = True
        try:
            # Capture the old identity, then use the committed cell coordinates
            # instead of the legacy Enter handler's row-minus-one convention.
            grid.SetCellValue(row, col, old)
            snapshot(CellEvent(grid, row, col))
            grid.SetCellValue(row, col, value)
            namespace[key] = link.uk = 0
            changed(CellEvent(grid, row, col))
            if grid.GetCellValue(row, col) != old:
                self.dirty = (grid, row)
            self.selected[grid] = (grid, row, col,
                                   grid.GetCellValue(row, col))
            self.editing = None
            return True
        except Exception as error:
            grid.SetCellValue(row, col, old)
            wx.MessageBox('Cell edit failed:\n{0}'.format(error),
                          'Edit parameter', wx.OK | wx.ICON_ERROR, self.frame)
            return False
        finally:
            namespace[key], link.uk = previous_key, previous_uk
            self.applying = False

    def commit_cell(self):
        active = self.editing or self.pending
        if active is None:
            return True
        grid = active[0]
        self.allow_commit = True
        try:
            if grid.IsCellEditControlEnabled():
                grid.SaveEditControlValue()
                grid.DisableCellEditControl()
            success = self.apply_pending()
            self.editing = None
            return success
        finally:
            self.allow_commit = False

    def flush(self):
        if not self.commit_cell():
            return False
        if self.dirty is None:
            return True
        self.busy = True
        try:
            if not self.finish():
                return False
            self.dirty = None
            self.refreshes.clear()
            return True
        finally:
            self.busy = False

    def row_identity(self, grid, row):
        return tuple(grid.GetCellValue(row, col)
                     for col in self.grids[grid][5])

    def write_cell(self, grid, row, col, value):
        """Use the same transaction for clipboard edits that have no editor."""
        if not self.commit_cell():
            return False
        target = self.row_identity(grid, row)
        if self.dirty and self.dirty != (grid, row):
            if not self.flush():
                return False
            if (row >= grid.GetNumberRows() or
                    self.row_identity(grid, row) != target):
                matches = [i for i in range(grid.GetNumberRows())
                           if self.row_identity(grid, i) == target]
                if len(matches) != 1:
                    return False
                row = matches[0]
        old = grid.GetCellValue(row, col)
        grid.SetGridCursor(row, col)
        grid.SetCellValue(row, col, value)
        self.pending = (grid, row, col, old)
        return self.apply_pending()

    def select(self, grid, event):
        if self.busy or self.applying or self.closing:
            event.Skip()
            return
        row, col = event.GetRow(), event.GetCol()
        if self.enabled() and not self.frame.flagPaste:
            active = self.active()
            if active and active[0] is not grid:
                event.Veto()
                wx.CallAfter(self.focus)
                return
            target = self.row_identity(grid, row)
            if not self.commit_cell():
                event.Veto()
                wx.CallAfter(self.focus)
                return
            if self.dirty and self.dirty[1] != row:
                if not self.flush():
                    event.Veto()
                    wx.CallAfter(self.focus)
                    return
                # An ID/number edit can reorder the refreshed grid.
                if (row >= grid.GetNumberRows() or
                        self.row_identity(grid, row) != target):
                    matches = [i for i in range(grid.GetNumberRows())
                               if self.row_identity(grid, i) == target]
                    event.Veto()
                    if len(matches) == 1:
                        wx.CallAfter(grid.SetGridCursor, matches[0], col)
                    return
        self.grids[grid][1](event)
        self.selected[grid] = (grid, row, col, grid.GetCellValue(row, col))
        event.Skip()

    def page_changing(self, event):
        if self.enabled() and self.active() and not self.busy:
            event.Veto()
            wx.CallAfter(self.focus)
        else:
            event.Skip()

    def other_grid_selection(self, event):
        if self.enabled() and self.active() and not self.busy:
            event.Veto()
            wx.CallAfter(self.focus)
        else:
            event.Skip()

    def focus_changed(self, event):
        if self.enabled() and self.active() and not self.busy:
            window = event.GetWindow()
            grid = self.active()[0]
            while window and window is not grid:
                window = window.GetParent()
            if window is None:
                wx.CallAfter(self.focus)
        event.Skip()

    def button(self, event):
        if self.enabled() and self.active() and not self.busy:
            if not self.commit_cell():
                wx.CallAfter(self.focus)
                return
            had_changes = self.dirty is not None
            if not self.flush():
                wx.CallAfter(self.focus)
                return
            # The Power Flow button's original action is the calculation itself.
            if (had_changes and event.GetEventObject() in
                    (self.frame.PowerFlowRefresh, self.frame.m_tool0)):
                return
        event.Skip()

    def discard_active_cell(self):
        self.closing = True
        self.pending = None
        if self.editing:
            grid, row, col, old = self.editing
            editor = grid.GetCellEditor(row, col)
            try:
                editor.Reset()
                grid.DisableCellEditControl()
                grid.SetCellValue(row, col, old)
            finally:
                editor.DecRef()
        self.editing = self.dirty = None
        self.refreshes.clear()
        # Pop our handlers before wx destroys their windows.
        for window, handler in reversed(self.handlers):
            window.RemoveEventHandler(handler)
        self.handlers = []
