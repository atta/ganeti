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

"""Pytest tests for the conversion of networks by cfgupgrade."""

import copy

from ganeti import constants
from ganeti.tools import cfgupgrade


def _Bitmap(size, ones):
  return "".join("1" if idx in ones else "0" for idx in range(size))


def _OldNetwork():
  return {
    "name": "net",
    "network": "192.0.2.0/28",
    "gateway": "192.0.2.1",
    # network, gateway, .5, .6, .9 and broadcast address
    "ext_reservations": _Bitmap(16, [0, 1, 5, 6, 9, 15]),
    "reservations": _Bitmap(16, [3]),
    }


def _NewNetwork():
  return {
    "name": "net",
    "network": "192.0.2.0/28",
    "gateway": "192.0.2.1",
    "reserved_ranges": [
      ["192.0.2.5", "192.0.2.6", constants.RESERVATION_EXTERN],
      ["192.0.2.9", "192.0.2.9", constants.RESERVATION_EXTERN],
      ],
    }


def _Config(net, nics):
  return {
    "networks": {"net-uuid": net},
    "instances": {
      "inst-uuid": {"nics": [dict(nic, network="net-uuid") for nic in nics]},
      },
    }


def _Downgrade(config_data):
  upgrade = cfgupgrade.CfgUpgrade(None, None)
  upgrade.config_data = config_data
  upgrade.DowngradeNetworks()
  return (upgrade.config_data, upgrade.errors)


def test_upgrade():
  net = _OldNetwork()
  cfgupgrade.CfgUpgrade._UpgradeNetworkReservations(net)
  assert net == _NewNetwork()


def test_upgrade_without_reservations():
  net = {"name": "net", "network": "192.0.2.0/28"}
  cfgupgrade.CfgUpgrade._UpgradeNetworkReservations(net)
  assert net["reserved_ranges"] == []


def test_upgrade_already_upgraded():
  net = _NewNetwork()
  cfgupgrade.CfgUpgrade._UpgradeNetworkReservations(net)
  assert net == _NewNetwork()


def test_downgrade():
  (config_data, errors) = _Downgrade(_Config(_NewNetwork(),
                                             [{"ip": "192.0.2.3"}, {}]))
  assert not errors
  assert config_data["networks"]["net-uuid"] == _OldNetwork()


def test_downgrade_twice():
  (config_data, _) = _Downgrade(_Config(_NewNetwork(), [{"ip": "192.0.2.3"}]))
  expected = copy.deepcopy(config_data)
  (config_data, errors) = _Downgrade(config_data)
  assert not errors
  assert config_data == expected


def _AssertDowngradeFails(net, nics=None):
  config_data = _Config(net, nics or [])
  (result, errors) = _Downgrade(copy.deepcopy(config_data))
  assert errors
  assert result == config_data


def test_downgrade_shared():
  net = _NewNetwork()
  net["reserved_ranges"][0][2] = constants.RESERVATION_SHARED
  _AssertDowngradeFails(net)


def test_downgrade_ipv6_reservation():
  net = _NewNetwork()
  net["network6"] = "2001:db8::/64"
  net["reserved_ranges"].append(["2001:db8::5", "2001:db8::5",
                                 constants.RESERVATION_EXTERN])
  _AssertDowngradeFails(net)


def test_downgrade_ipv6_nic():
  net = _NewNetwork()
  net["network6"] = "2001:db8::/64"
  _AssertDowngradeFails(net, [{"ip": "2001:db8::5"}])


def test_downgrade_network_size():
  net = _NewNetwork()
  net["network"] = "192.0.2.0/31"
  net["reserved_ranges"] = []
  _AssertDowngradeFails(net)


def test_upgrade_type_and_additional():
  config_data = _Config(_OldNetwork(), [{"ip": "192.0.2.3"}])
  upgrade = cfgupgrade.CfgUpgrade(None, None)
  upgrade.config_data = config_data
  upgrade.UpgradeNetworks()
  upgrade.UpgradeNics()
  assert not upgrade.errors
  assert config_data["networks"]["net-uuid"]["type"] == \
    constants.NETWORK_TYPE_LAYER2_LAYER3
  assert config_data["instances"]["inst-uuid"]["nics"][0]["additional"] == []


def test_downgrade_drops_type_and_additional():
  net = _NewNetwork()
  net["type"] = constants.NETWORK_TYPE_LAYER2_LAYER3
  (config_data, errors) = _Downgrade(_Config(net, [{"ip": "192.0.2.3",
                                                    "additional": []}]))
  assert not errors
  assert config_data["networks"]["net-uuid"] == _OldNetwork()
  assert "additional" not in config_data["instances"]["inst-uuid"]["nics"][0]


def test_downgrade_layer3():
  net = _NewNetwork()
  net["type"] = constants.NETWORK_TYPE_LAYER3
  _AssertDowngradeFails(net)


def test_downgrade_additional():
  _AssertDowngradeFails(_NewNetwork(),
                        [{"additional": [{"network": "l3", "ip": "fe80::2"}]}])


def test_downgrade_no_ipv4():
  net = _NewNetwork()
  del net["network"]
  net["reserved_ranges"] = []
  _AssertDowngradeFails(net)
