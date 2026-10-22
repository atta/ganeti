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

"""Pytest tests for the IPv4 address pools of networks."""

import ipaddress

import pytest

from ganeti import errors
from ganeti import network
from ganeti import objects


def _InitPool(subnet, gateway=None):
  net = objects.Network(name="net", network=subnet, gateway=gateway)
  return network.AddressPool.InitializeNetwork(net)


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
])
def test_counts(subnet, size, free):
  pool = _InitPool(subnet)
  assert pool.GetFreeCount() == free
  assert pool.GetFreeCount() + pool.GetReservedCount() == size


def test_point_to_point_gateway():
  pool = _InitPool("192.0.2.0/31", gateway="192.0.2.0")
  assert pool.GetExternalReservations() == ["192.0.2.0"]
  assert pool.GenerateFree() == "192.0.2.1"


def test_single_address_offlink_gateway():
  pool = _InitPool("192.0.2.1/32", gateway="169.254.0.1")
  assert pool.GetExternalReservations() == []
  assert pool.GenerateFree() == "192.0.2.1"
  pool.Validate()


def test_single_address_full():
  pool = _InitPool("192.0.2.1/32")
  pool.Reserve("192.0.2.1")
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
  "10.0.0.0/15",
  "2001:db8::/64",
  "192.0.2.1/24",
])
def test_invalid_subnet(subnet):
  with pytest.raises(errors.AddressPoolError):
    _InitPool(subnet)


def test_no_ipv4_subnet():
  net = objects.Network(name="net", network6="2001:db8::/64")
  pool = network.AddressPool.InitializeNetwork(net)
  assert net.reservations is None
  assert net.ext_reservations is None
  assert pool.GetFreeCount() == 0
  assert pool.GetReservedCount() == 0
  assert pool.GetMap() == ""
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
