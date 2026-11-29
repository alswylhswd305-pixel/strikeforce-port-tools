# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
import unittest
from auto_bisect import search
class Tests(unittest.TestCase):
 def test_boundary(self): self.assertEqual(search(list(range(128)),lambda x:int(x>=73)),73)
 def test_adjacent(self): self.assertEqual(search([0,1],lambda x:x),1)
 def test_unknown(self):
  with self.assertRaises(RuntimeError): search([0,1,2],lambda x:{0:0,1:125,2:1}[x])
 def test_bad_endpoint(self):
  with self.assertRaises(RuntimeError): search([0,1],lambda x:0)
if __name__=='__main__': unittest.main()
