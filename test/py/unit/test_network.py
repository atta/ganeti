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

"""Pytest tests for the address pools of networks."""

import ipaddress

import pytest

from ganeti import constants
from ganeti import errors
from ganeti import ht
from ganeti import network
from ganeti import objects


def _InitPool(subnet=None, gateway=None, subnet6=None, gateway6=None,
              used=None):
  net = objects.Network(name="net", network=subnet, gateway=gateway,
                        network6=subnet6, gateway6=gateway6)
  network.AddressPool.InitializeNetwork(net)
  return network.AddressPool(net, used=used)


@pytest.mark.parametrize("subnet, expected", [
  ("192.0.2.0/24", ["192.0.2.0", "192.0.2.255"]),
  ("192.0.2.0/30", ["192.0.2.0", "192.0.2.3"]),
  ("192.0.2.0/31", []),
  ("192.0.2.1/32", []),
  ("2001:db8::/64", ["2001:db8::"]),
  ("2001:db8::/126", ["2001:db8::"]),
  ("2001:db8::/127", []),
  ("2001:db8::1/128", []),
])
def test_system_reservations(subnet, expected):
  result = network.GetSystemReservations(ipaddress.ip_network(subnet))
  assert [str(addr) for addr in result] == expected


@pytest.mark.parametrize("subnet, size, free", [
  ("192.0.2.0/24", 256, 254),
  ("192.0.2.0/30", 4, 2),
  ("192.0.2.0/31", 2, 2),
  ("192.0.2.1/32", 1, 1),
  ("10.0.0.0/8", 2 ** 24, 2 ** 24 - 2),
])
def test_counts(subnet, size, free):
  pool = _InitPool(subnet)
  assert pool.GetFreeCount() == free
  assert pool.GetFreeCount() + pool.GetReservedCount() == size


def test_counts_ipv6():
  pool = _InitPool(subnet6="2001:db8::/64", gateway6="2001:db8::1",
                   used=["2001:db8::2"])
  assert pool.GetReservedCount() == 3
  assert pool.GetFreeCount() == 2 ** 64 - 3


def test_counts_both_families():
  pool = _InitPool("192.0.2.0/30", subnet6="2001:db8::/126")
  assert pool.GetFreeCount() == 2 + 3
  assert pool.GetReservedCount() == 2 + 1


def test_point_to_point_gateway():
  pool = _InitPool("192.0.2.0/31", gateway="192.0.2.0")
  assert pool.GetExternalReservations() == []
  assert pool.IsSystemReserved("192.0.2.0")
  assert pool.GenerateFree() == "192.0.2.1"


def test_single_address_offlink_gateway():
  pool = _InitPool("192.0.2.1/32", gateway="169.254.0.1")
  assert not pool.IsSystemReserved("169.254.0.1")
  assert pool.GenerateFree() == "192.0.2.1"
  pool.Validate()


def test_single_address_full():
  pool = _InitPool("192.0.2.1/32", used=["192.0.2.1"])
  assert pool.IsFull()
  with pytest.raises(errors.AddressPoolError):
    pool.GenerateFree()


@pytest.mark.parametrize("subnet, gateway", [
  ("192.0.2.0/24", "198.51.100.1"),
  ("192.0.2.0/31", "198.51.100.1"),
  ("192.0.2.1/32", "fe80::1"),
])
def test_invalid_gateway(subnet, gateway):
  with pytest.raises(errors.AddressPoolError):
    _InitPool(subnet, gateway=gateway)


@pytest.mark.parametrize("subnet", [
  "2001:db8::/64",
  "192.0.2.1/24",
])
def test_invalid_subnet(subnet):
  with pytest.raises(errors.AddressPoolError):
    _InitPool(subnet)


def test_no_subnet():
  pool = _InitPool()
  assert pool.GetFreeCount() == 0
  assert pool.GetReservedCount() == 0
  assert pool.GetMap(pool.network) is None
  assert not pool.Contains("192.0.2.1")
  with pytest.raises(errors.AddressPoolError):
    pool.GenerateFree()
  with pytest.raises(errors.AddressPoolError):
    pool.Reserve("192.0.2.1")
  with pytest.raises(errors.AddressPoolError):
    pool.CheckGateway("192.0.2.1")


@pytest.mark.parametrize("subnet, gateway, valid", [
  ("2001:db8::/64", "2001:db8::1", True),
  ("2001:db8::/64", "fe80::1", True),
  ("2001:db8::/64", "2001:db8:1::1", False),
  ("2001:db8::1/128", "2001:db8:1::1", True),
  ("2001:db8::1/128", "fe80::1", True),
  (None, "2001:db8::1", True),
])
def test_ipv6_gateway(subnet, gateway, valid):
  net = objects.Network(name="net", network6=subnet, gateway6=gateway)
  if valid:
    network.AddressPool.InitializeNetwork(net)
  else:
    with pytest.raises(errors.AddressPoolError):
      network.AddressPool.InitializeNetwork(net)


def test_ipv6_only():
  pool = _InitPool(subnet6="2001:db8::/64")
  assert pool.Contains("2001:db8::5")
  assert not pool.Contains("192.0.2.1")
  assert pool.GenerateFree() == "2001:db8::1"
  with pytest.raises(errors.AddressPoolError):
    pool.CheckGateway("192.0.2.1")


def test_generate_prefers_ipv4():
  pool = _InitPool("192.0.2.0/30", subnet6="2001:db8::/64",
                   used=["192.0.2.1"])
  assert pool.GenerateFree() == "192.0.2.2"


def test_generate_skips_used_and_reserved():
  pool = _InitPool("192.0.2.0/24", gateway="192.0.2.1",
                   used=["192.0.2.2", "192.0.2.6"])
  for addr in ["192.0.2.3", "192.0.2.4", "192.0.2.5"]:
    pool.Reserve(addr)
  assert pool.GenerateFree() == "192.0.2.7"


def test_generate_large_range():
  pool = _InitPool(subnet6="2001:db8::/64")
  pool.ranges = [(ipaddress.ip_address("2001:db8::1"),
                  ipaddress.ip_address("2001:db8::ffff:ffff:ffff"),
                  constants.RESERVATION_EXTERN)]
  assert pool.GenerateFree() == "2001:db8:0:0:1::"


def test_full_network():
  pool = _InitPool("192.0.2.0/30", used=["192.0.2.1"])
  pool.Reserve("192.0.2.2")
  assert pool.IsFull()
  with pytest.raises(errors.AddressPoolError):
    pool.GenerateFree()


def test_reserve_merges_ranges():
  pool = _InitPool("192.0.2.0/24", subnet6="2001:db8::/64")
  for addr in ["192.0.2.12", "192.0.2.10", "2001:db8::5", "192.0.2.11"]:
    pool.Reserve(addr)
  assert pool.net.reserved_ranges == [
    ["192.0.2.10", "192.0.2.12", constants.RESERVATION_EXTERN],
    ["2001:db8::5", "2001:db8::5", constants.RESERVATION_EXTERN],
    ]
  assert pool.GetExternalReservations() == ["192.0.2.10-192.0.2.12",
                                            "2001:db8::5"]


def test_reserve_doesnt_merge_kinds():
  pool = _InitPool("192.0.2.0/24")
  pool.Reserve("192.0.2.10")
  pool.Reserve("192.0.2.11", kind=constants.RESERVATION_SHARED)
  assert len(pool.net.reserved_ranges) == 2


def test_release_splits_ranges():
  pool = _InitPool("192.0.2.0/24")
  for addr in ["192.0.2.10", "192.0.2.11", "192.0.2.12"]:
    pool.Reserve(addr)
  pool.Release("192.0.2.11")
  assert pool.GetExternalReservations() == ["192.0.2.10", "192.0.2.12"]
  pool.Release("192.0.2.10")
  assert pool.GetExternalReservations() == ["192.0.2.12"]
  with pytest.raises(errors.AddressPoolError):
    pool.Release("192.0.2.10")


@pytest.mark.parametrize("addr", [
  "198.51.100.1",   # outside the network
  "192.0.2.0",      # network address
  "192.0.2.1",      # gateway
  "192.0.2.2",      # used by an instance
  "invalid",
])
def test_reserve_invalid(addr):
  pool = _InitPool("192.0.2.0/24", gateway="192.0.2.1", used=["192.0.2.2"])
  with pytest.raises(errors.AddressPoolError):
    pool.Reserve(addr)


def test_reserve_twice():
  pool = _InitPool("192.0.2.0/24")
  pool.Reserve("192.0.2.5")
  with pytest.raises(errors.AddressPoolError):
    pool.Reserve("192.0.2.5")


def test_ipv6_normalization():
  pool = _InitPool(subnet6="2001:db8::/64", used=["2001:0db8:0::2"])
  assert pool.IsUsed("2001:db8::2")
  pool.Reserve("2001:DB8::0003")
  assert pool.net.reserved_ranges == [
    ["2001:db8::3", "2001:db8::3", constants.RESERVATION_EXTERN]]


def test_map():
  pool = _InitPool("192.0.2.0/29", gateway="192.0.2.1", used=["192.0.2.3"])
  pool.Reserve("192.0.2.4")
  assert pool.GetMap(pool.network) == "XX.XX..X"


def test_iter_map():
  pool = _InitPool("192.0.2.0/24", subnet6="2001:db8::/64",
                   used=["192.0.2.70", "2001:db8::41"])
  pool.Reserve("192.0.2.60-192.0.2.65")
  pool.Reserve("192.0.2.128-192.0.2.200")

  lines = list(pool.IterMap(pool.network))
  assert [idx for (idx, _) in lines] == [0, 64, 128, 192]
  assert "".join(line for (_, line) in lines) == \
    "".join("." if pool.IsFree(str(addr)) else "X" for addr in pool.network)

  # huge prefixes are generated lazily
  lines = pool.IterMap(pool.network6)
  assert next(lines) == (0, "X" + "." * 63)
  assert next(lines) == (64, ".X" + "." * 62)


def test_map_too_large():
  for (subnet, subnet6, small, small6) in [
      ("10.0.0.0/15", "2001:db8::/64", False, False),
      ("10.0.0.0/16", "2001:db8::/111", True, False),
      ("10.0.0.0/8", "2001:db8::/112", False, True),
      ]:
    pool = _InitPool(subnet, subnet6=subnet6)
    assert (pool.GetMap(pool.network) is not None) == small
    assert (pool.GetMap(pool.network6) is not None) == small6


@pytest.mark.parametrize("value, expected", [
  ("192.0.2.1", ("192.0.2.1", "192.0.2.1")),
  ("192.0.2.1-192.0.2.9", ("192.0.2.1", "192.0.2.9")),
  ("192.0.2.1-192.0.2.1", ("192.0.2.1", "192.0.2.1")),
  ("2001:db8::1-2001:db8::ff", ("2001:db8::1", "2001:db8::ff")),
  ("192.0.2.9-192.0.2.1", None),
  ("192.0.2.1-2001:db8::1", None),
  ("192.0.2.1-192.0.2.2-192.0.2.3", None),
  ("192.0.2.1-", None),
  ("-192.0.2.1", None),
  ("192.0.2.1-9", None),
  ("", None),
])
def test_parse_ip_range(value, expected):
  if expected is None:
    with pytest.raises(errors.AddressPoolError):
      network.ParseIpRange(value)
  else:
    assert tuple(map(str, network.ParseIpRange(value))) == expected
  assert ht.TIPAddressRange(value) == (expected is not None)


def test_reserve_range_skips_system_reservations():
  pool = _InitPool("192.0.2.0/24", gateway="192.0.2.5")
  pool.Reserve("192.0.2.0-192.0.2.9")
  assert pool.GetExternalReservations() == ["192.0.2.1-192.0.2.4",
                                            "192.0.2.6-192.0.2.9"]
  pool.Reserve("192.0.2.200-192.0.2.255")
  assert pool.GenerateFree() == "192.0.2.10"
  assert pool.GetFreeCount() == 190

  # the gateway becomes free with the setting
  pool.net.gateway = None
  pool = network.AddressPool(pool.net)
  assert pool.IsFree("192.0.2.5")


def test_reserve_range_overlapping():
  pool = _InitPool("192.0.2.0/24")
  pool.Reserve("192.0.2.10-192.0.2.20")
  pool.Reserve("192.0.2.15-192.0.2.30")
  pool.Reserve("192.0.2.12-192.0.2.14")
  assert pool.GetExternalReservations() == ["192.0.2.10-192.0.2.30"]


def test_reserve_range_used():
  pool = _InitPool("192.0.2.0/24", used=["192.0.2.15"])
  with pytest.raises(errors.AddressPoolError, match="192.0.2.15 is used"):
    pool.Reserve("192.0.2.10-192.0.2.20")
  assert pool.GetExternalReservations() == []


@pytest.mark.parametrize("value", [
  "192.0.2.250-192.0.3.5",
  "198.51.100.1-198.51.100.5",
])
def test_range_outside_network(value):
  pool = _InitPool("192.0.2.0/24")
  with pytest.raises(errors.AddressPoolError, match="not inside the network"):
    pool.Reserve(value)
  with pytest.raises(errors.AddressPoolError, match="not inside the network"):
    pool.Release(value)


def test_release_range():
  pool = _InitPool("192.0.2.0/24")
  pool.Reserve("192.0.2.16-192.0.2.31")
  pool.Release("192.0.2.20-192.0.2.23")
  assert pool.GetExternalReservations() == ["192.0.2.16-192.0.2.19",
                                            "192.0.2.24-192.0.2.31"]
  with pytest.raises(errors.AddressPoolError, match="not reserved"):
    pool.Release("192.0.2.20-192.0.2.23")
  # spans several ranges, a gap and the broadcast address
  pool.Release("192.0.2.18-192.0.2.255")
  assert pool.GetExternalReservations() == ["192.0.2.16-192.0.2.17"]


def test_huge_ipv6_range():
  pool = _InitPool(subnet6="2001:db8::/64", used=["2001:db8::ff:5"])
  pool.Reserve("2001:db8::1:0:0-2001:db8::ffff:ffff:ffff:ffff")
  assert pool.GetFreeCount() == 2 ** 32 - 2
  pool.Release("2001:db8::-2001:db8::ffff:ffff:ffff:ffff")
  assert pool.net.reserved_ranges == []


def test_check_addresses_in_network():
  net = objects.Network(name="net", network6="2001:db8::/64",
                        reserved_ranges=[["2001:db8::5", "2001:db8::5",
                                          constants.RESERVATION_EXTERN]])
  network.AddressPool(net, used=["2001:db8::6"]).CheckAddressesInNetwork()

  net.network6 = "2001:db8:1::/64"
  pool = network.AddressPool(net, used=[])
  with pytest.raises(errors.AddressPoolError):
    pool.CheckAddressesInNetwork()

  net.reserved_ranges = []
  pool = network.AddressPool(net, used=["2001:db8::6"])
  with pytest.raises(errors.AddressPoolError):
    pool.CheckAddressesInNetwork()


def test_get_used_addresses():
  def _Inst(*nics):
    return objects.Instance(nics=[objects.NIC(network=net, ip=ip)
                                  for (net, ip) in nics])
  instances = [
    _Inst(("net1", "192.0.2.1"), ("net2", "192.0.2.2")),
    _Inst(("net1", None), (None, "192.0.2.3"), ("net1", "2001:db8::1")),
    ]
  assert network.GetUsedAddresses("net1", instances) == ["192.0.2.1",
                                                         "2001:db8::1"]


@pytest.mark.parametrize("value, expected", [
  ("192.0.2.1", ("192.0.2.1", constants.RESERVATION_EXTERN)),
  ("192.0.2.1=extern", ("192.0.2.1", constants.RESERVATION_EXTERN)),
  ("fe80::2=shared", ("fe80::2", constants.RESERVATION_SHARED)),
  ("192.0.2.1-192.0.2.9=shared",
   ("192.0.2.1-192.0.2.9", constants.RESERVATION_SHARED)),
  ("fe80::1-fe80::9", ("fe80::1-fe80::9", constants.RESERVATION_EXTERN)),
])
def test_parse_reserved_ip(value, expected):
  assert network.ParseReservedIp(value) == expected
  assert ht.TReservedIP(value)


@pytest.mark.parametrize("value", [
  "192.0.2.1=other",
  "192.0.2.1=shared=extern",
  "192.0.2.1=",
  "=shared",
  "192.0.2.1=shared-192.0.2.9=shared",
  "192.0.2.9-192.0.2.1=shared",
])
def test_parse_reserved_ip_invalid(value):
  with pytest.raises(errors.AddressPoolError):
    network.ParseReservedIp(value)
  assert not ht.TReservedIP(value)


def test_reserve_shared_used():
  pool = _InitPool("192.0.2.0/24", used=["192.0.2.5", "192.0.2.5"])
  pool.Reserve("192.0.2.5", kind=constants.RESERVATION_SHARED)
  assert pool.GetReservations(constants.RESERVATION_SHARED) == ["192.0.2.5"]
  assert pool.GetUseCount("192.0.2.5") == 2
  # used shared addresses are counted once
  assert pool.GetReservedCount() == 3


def test_change_kind():
  pool = _InitPool("192.0.2.0/24")
  pool.Reserve("192.0.2.5")
  pool.Reserve("192.0.2.6")
  pool.Reserve("192.0.2.5", kind=constants.RESERVATION_SHARED)
  assert pool.GetExternalReservations() == ["192.0.2.6"]
  assert pool.GetReservations(constants.RESERVATION_SHARED) == ["192.0.2.5"]
  pool.Reserve("192.0.2.5", kind=constants.RESERVATION_EXTERN)
  assert pool.GetExternalReservations() == ["192.0.2.5-192.0.2.6"]
  with pytest.raises(errors.AddressPoolError):
    pool.Reserve("192.0.2.5", kind=constants.RESERVATION_EXTERN)


@pytest.mark.parametrize("users, can_release, can_change_to_extern", [
  (0, True, True),
  (1, True, False),
  (2, False, False),
])
def test_shared_rules(users, can_release, can_change_to_extern):
  def _Pool():
    net = objects.Network(name="net", network="192.0.2.0/24",
                          reserved_ranges=[["192.0.2.5", "192.0.2.5",
                                            constants.RESERVATION_SHARED]])
    return network.AddressPool(net, used=["192.0.2.5"] * users)

  pool = _Pool()
  if can_release:
    pool.Release("192.0.2.5")
    assert pool.GetReservationKind("192.0.2.5") is None
  else:
    with pytest.raises(errors.AddressPoolError):
      pool.Release("192.0.2.5")

  pool = _Pool()
  if can_change_to_extern:
    pool.Reserve("192.0.2.5")
    assert pool.GetExternalReservations() == ["192.0.2.5"]
  else:
    with pytest.raises(errors.AddressPoolError):
      pool.Reserve("192.0.2.5")


def test_shared_not_allocated():
  pool = _InitPool("192.0.2.0/30")
  pool.Reserve("192.0.2.1", kind=constants.RESERVATION_SHARED)
  assert pool.GenerateFree() == "192.0.2.2"


def test_change_kind_of_range():
  pool = _InitPool("192.0.2.0/24", used=["192.0.2.25"])
  pool.Reserve("192.0.2.10-192.0.2.19")
  pool.Reserve("192.0.2.15-192.0.2.30", kind=constants.RESERVATION_SHARED)
  assert pool.net.reserved_ranges == [
    ["192.0.2.10", "192.0.2.14", constants.RESERVATION_EXTERN],
    ["192.0.2.15", "192.0.2.30", constants.RESERVATION_SHARED],
    ]

  # contains a used address
  with pytest.raises(errors.AddressPoolError):
    pool.Reserve("192.0.2.20-192.0.2.29")
  pool.Reserve("192.0.2.15-192.0.2.24")
  assert pool.net.reserved_ranges == [
    ["192.0.2.10", "192.0.2.24", constants.RESERVATION_EXTERN],
    ["192.0.2.25", "192.0.2.30", constants.RESERVATION_SHARED],
    ]


def test_release_shared_range_used():
  pool = _InitPool("192.0.2.0/24", used=["192.0.2.25"] * 2)
  pool.Reserve("192.0.2.20-192.0.2.30", kind=constants.RESERVATION_SHARED)
  before = list(pool.net.reserved_ranges)
  with pytest.raises(errors.AddressPoolError, match="used by 2 instance NICs"):
    pool.Release("192.0.2.20-192.0.2.30")
  assert pool.net.reserved_ranges == before
  pool.Release("192.0.2.26-192.0.2.30")
  assert pool.GetReservations(constants.RESERVATION_SHARED) == \
    ["192.0.2.20-192.0.2.25"]
