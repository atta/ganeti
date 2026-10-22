#
#

# Copyright (C) 2026 the Ganeti project
# All rights reserved.
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are
# met:
#
# 1. Redistributions of source code must retain the above copyright notice,
# this list of conditions and the following disclaimer.
#
# 2. Redistributions in binary form must reproduce the above copyright
# notice, this list of conditions and the following disclaimer in the
# documentation and/or other materials provided with the distribution.
#
# THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS
# IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED
# TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR
# PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR
# CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL,
# EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO,
# PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR
# PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF
# LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING
# NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
# SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

"""Pytest tests for gnt-network."""

from unittest import mock

import pytest

from ganeti import constants
from ganeti.client import gnt_network


_NETWORK = {
  "name": "net",
  "uuid": "net-uuid",
  "serial_no": 1,
  "network": "192.0.2.0/29",
  "network6": "2001:db8::/64",
  "map": "XX.X...X",
  "map6": None,
  "free_count": 4,
  "reserved_count": 4,
  "external_reservations": "192.0.2.3, 2001:db8::50-2001:db8::5f",
  "inst_list": ["inst1", "inst2"],
}

_INSTANCES = {
  "inst1": {"nic.ips": ["192.0.2.1", None], "nic.networks": ["net-uuid"] * 2},
  "inst2": {"nic.ips": ["2001:db8::41"], "nic.networks": ["net-uuid"]},
}


class _FakeClient:
  """Answers queries from dictionaries, unknown fields being unavailable."""

  def QueryNetworks(self, names=None, fields=None, use_locking=None):
    return [[_NETWORK.get(field) for field in fields]]

  def QueryInstances(self, names, fields, use_locking):
    result = []
    for name in names:
      data = dict(_INSTANCES[name], name=name)
      data["nic.additionals"] = [[] for _ in data["nic.ips"]]
      result.append([data[field] for field in fields])
    return result


class _Stop(Exception):
  pass


def _ShowNetwork(force, max_lines=None):
  lines = []

  def _ToStdout(fmt, *args):
    lines.append(fmt % args if args else fmt)
    if len(lines) == max_lines:
      raise _Stop()

  with mock.patch.object(gnt_network, "GetClient", _FakeClient), \
       mock.patch.object(gnt_network, "ToStdout", _ToStdout):
    if max_lines is None:
      gnt_network.ShowNetworkConfig(mock.Mock(force=force), ["net"])
    else:
      with pytest.raises(_Stop):
        gnt_network.ShowNetworkConfig(mock.Mock(force=force), ["net"])
  return lines


def test_info_large_map_hidden():
  lines = _ShowNetwork(False)
  idx = lines.index("  Usage map:")
  assert lines[idx + 1].split() == ["0", "XX.X...X", "63"]

  (note, ) = [line for line in lines if "IPv6 usage map" in line]
  assert "more than %d addresses" % constants.NETWORK_MAP_MAX_SIZE in note
  assert "--force" in note
  # the rest is shown as usual
  assert "    inst1: 0:192.0.2.1, 1:None" in lines
  assert "    inst2: 0:2001:db8::41" in lines


def test_info_force_prints_large_map():
  # the /64 would never finish, so stop after some lines
  lines = _ShowNetwork(True, max_lines=30)
  idx = lines.index("  IPv6 usage map:")
  assert lines[idx + 1].split() == ["0", "X" + "." * 63, "63"]
  assert lines[idx + 2].split() == ["64", ".X" + "." * 14 + "X" * 16 +
                                    "." * 32, "127"]
