# -*- coding: utf-8 -*-
"""Run with the release Python/wx runtime; no PSSE case is opened."""
from __future__ import print_function
import ast
import os

import wx
from Tool_V3 import MyFrame1


root = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(root, 'Tool_V3_Fcn.py'), 'rb') as source:
    tree = ast.parse(source.read())
frame_class = next(node for node in tree.body
                   if isinstance(node, ast.ClassDef) and node.name == 'CustomMyframe1')
handlers = [node for node in frame_class.body
            if isinstance(node, ast.FunctionDef) and node.name in
            ('m_splitter41OnIdle', 'm_splitter2OnIdle', '_set_startup_grid_rows')]
assert len(handlers) == 3
module = ast.parse('class StartupFrame(MyFrame1): pass')
module.body[0].body = handlers
namespace = {'wx': wx, 'MyFrame1': MyFrame1}
exec(compile(module, '<startup layout>', 'exec'), namespace)

app = wx.App(False)
frame = namespace['StartupFrame'](None)
try:
    frame.SetPosition((-10000, -10000))
    frame.Show()
    for unused in range(3):
        wx.Yield()
        app.ProcessIdle()
    for grid, rows, total in ((frame.gridBusInfo, 10, 100),
                               (frame.gridSearch, 5, 11000)):
        expected = sum(grid.GetRowSize(row) for row in range(rows))
        actual = grid.GetGridWindow().GetClientSize().GetHeight()
        assert actual == expected, (rows, expected, actual)
        assert grid.GetNumberRows() == total
        grid.SetGridCursor(total - 1, 0)
        grid.MakeCellVisible(total - 1, 0)
        assert grid.IsVisible(total - 1, 0), 'Remaining rows must stay scrollable'
    assert frame.m_panel8.GetClientSize().GetHeight() >= 100
    frame.m_splitter41.SetSashPosition(frame.m_splitter41.GetSashPosition() + 20)
    frame.m_splitter2.SetSashPosition(frame.m_splitter2.GetSashPosition() + 20)
    positions = (frame.m_splitter41.GetSashPosition(),
                 frame.m_splitter2.GetSashPosition())
    app.ProcessIdle()
    assert positions == (frame.m_splitter41.GetSashPosition(),
                         frame.m_splitter2.GetSashPosition())
    print('Startup layout passed: 10 element rows, 5 bus rows, scrolling and sash resizing retained.')
finally:
    frame.Destroy()
    wx.Yield()
