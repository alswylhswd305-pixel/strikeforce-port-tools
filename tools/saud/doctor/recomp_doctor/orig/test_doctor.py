# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
import unittest
from doctor import analyze,compare
class Tests(unittest.TestCase):
 def test_cycle(self):
  rows=[dict(event=e,thread=t,lock=l) for e,t,l in [('acquire','a','x'),('acquire','b','y'),('wait','a','y'),('wait','b','x')]]
  self.assertEqual(analyze(rows)['suspected_cycles'],[['a','b']])
 def test_no_cycle(self): self.assertEqual(analyze([])['suspected_cycles'],[])
 def test_compare(self):
  a=[dict(event='checkpoint',name='stage',state={'id':1})]; b=[dict(event='checkpoint',name='stage',state={'id':2})]; self.assertEqual(len(compare(a,b)['differences']),1)
 def test_empty(self): self.assertFalse(compare([],[])['comparable'])
if __name__=='__main__': unittest.main()
