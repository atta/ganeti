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

"""Pytest tests for the additional addresses of NICs."""

import pytest

from ganeti import constants
from ganeti import errors
from ganeti import network
from ganeti import objects
from ganeti.cmdlib import instance_utils


@pytest.mark.parametrize("value, expected", [
  (None, []),
  ("", []),
  ("none", []),
  ("net:192.0.2.1", [("net", "192.0.2.1")]),
  ("net:pool", [("net", constants.NIC_IP_POOL)]),
  ("net:POOL", [("net", constants.NIC_IP_POOL)]),
  ("pub6:pool+ll:fe80::2+vip:198.51.100.10",
   [("pub6", constants.NIC_IP_POOL), ("ll", "fe80::2"),
    ("vip", "198.51.100.10")]),
])
def test_parse(value, expected):
  assert instance_utils.ParseNicAdditional(value) == expected


@pytest.mark.parametrize("value", [
  "net",
  "net:",
  ":192.0.2.1",
  "net:192.0.2.1+",
  "net:invalid",
  "net:fe80::2::1",
])
def test_parse_invalid(value):
  with pytest.raises(errors.OpPrereqError):
    instance_utils.ParseNicAdditional(value)


def _Network():
  return objects.Network(name="pub6", uuid="pub6-uuid",
                         network6="2001:db8::/64", gateway6="fe80::1",
                         type=constants.NETWORK_TYPE_LAYER3)


def test_hooks_dict():
  netinfo = _Network().ToDict()
  env = objects.NIC.AdditionalHooksDict([("2001:db8::42", netinfo),
                                         ("198.51.100.10", None)],
                                        "INSTANCE_NIC0_")
  assert env == {
    "INSTANCE_NIC0_ADDITIONAL_COUNT": "2",
    "INSTANCE_NIC0_ADDITIONAL0_IP": "2001:db8::42",
    "INSTANCE_NIC0_ADDITIONAL0_NETWORK_NAME": "pub6",
    "INSTANCE_NIC0_ADDITIONAL0_NETWORK_UUID": "pub6-uuid",
    "INSTANCE_NIC0_ADDITIONAL0_NETWORK_TAGS": "",
    "INSTANCE_NIC0_ADDITIONAL0_NETWORK_SUBNET6": "2001:db8::/64",
    "INSTANCE_NIC0_ADDITIONAL0_NETWORK_GATEWAY6": "fe80::1",
    "INSTANCE_NIC0_ADDITIONAL0_NETWORK_TYPE": constants.NETWORK_TYPE_LAYER3,
    "INSTANCE_NIC0_ADDITIONAL0_SHARED": "False",
    "INSTANCE_NIC0_ADDITIONAL1_IP": "198.51.100.10",
    "INSTANCE_NIC0_ADDITIONAL1_SHARED": "False",
    }
  # the network information is not modified
  assert netinfo == _Network().ToDict()


def test_nic_hooks_dict():
  nic = objects.NIC(additional=[{"network": "pub6-uuid", "ip": "2001:db8::42",
                                 "netinfo": _Network().ToDict()}])
  env = nic.GetAdditionalHooksDict()
  assert env["ADDITIONAL_COUNT"] == "1"
  assert env["ADDITIONAL0_IP"] == "2001:db8::42"
  assert env["ADDITIONAL0_NETWORK_SUBNET6"] == "2001:db8::/64"


def test_nic_without_additional():
  nic = objects.NIC.FromDict({"mac": "aa:00:00:00:00:01"})
  assert nic.GetAdditional() == []
  assert nic.GetAdditionalHooksDict() == {"ADDITIONAL_COUNT": "0"}


def test_used_addresses():
  instances = [
    objects.Instance(nics=[
      objects.NIC(network="net", ip="192.0.2.1",
                  additional=[{"network": "l3", "ip": "2001:db8::1"},
                              {"network": "other", "ip": "2001:db8::2"}]),
      objects.NIC(network="l3-unrelated"),
      ]),
    objects.Instance(nics=[
      objects.NIC(additional=[{"network": "l3", "ip": "2001:db8::3"}]),
      ]),
    ]
  assert network.GetUsedAddresses("l3", instances) == ["2001:db8::1",
                                                       "2001:db8::3"]
  assert network.GetUsedAddresses("net", instances) == ["192.0.2.1"]


def test_hooks_dict_shared():
  net = _Network()
  net.reserved_ranges = [["fe80::2", "fe80::2", constants.RESERVATION_SHARED]]
  env = objects.NIC.AdditionalHooksDict([("fe80::2", net.ToDict()),
                                         ("2001:db8::42", net.ToDict())])
  assert env["ADDITIONAL0_SHARED"] == "True"
  assert env["ADDITIONAL1_SHARED"] == "False"


def test_ip_shared():
  net = _Network()
  net.reserved_ranges = [["2001:db8::1", "2001:db8::1",
                          constants.RESERVATION_SHARED]]
  assert objects.NIC(ip="2001:db8::1", netinfo=net.ToDict()).IsIpShared()
  assert not objects.NIC(ip="2001:db8::2", netinfo=net.ToDict()).IsIpShared()
  assert not objects.NIC(ip="2001:db8::1").IsIpShared()


def test_instance_hook_env_shared():
  net = _Network()
  net.reserved_ranges = [["2001:db8::1", "2001:db8::1",
                          constants.RESERVATION_SHARED]]
  nics = [("nic0", "uuid0", "2001:db8::1", "aa:00:00:00:00:01",
           constants.NIC_MODE_ROUTED, "rt", "", net.uuid, net.ToDict())]
  env = instance_utils.BuildInstanceHookEnv(
    "inst", "node1", [], "os", "up", 128, 128, 1, nics, "diskless", [],
    {}, {}, constants.HT_FAKE, [],
    nics_additional=[[("2001:db8::1", net.ToDict())]])
  assert env["INSTANCE_NIC0_IP_SHARED"] == "True"
  assert env["INSTANCE_NIC0_ADDITIONAL_COUNT"] == "1"
  assert env["INSTANCE_NIC0_ADDITIONAL0_SHARED"] == "True"
