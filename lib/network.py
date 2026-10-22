#
#

# Copyright (C) 2011, 2012 Google Inc.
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


"""IP address pool management functions.

"""

import ipaddress

from ganeti.utils.bitarray_compat import bitarray

from ganeti import constants
from ganeti import errors


def _ComputeIpv4NumHosts(network_size):
  """Derives the number of hosts in an IPv4 network from the size.

  """
  return 2 ** (32 - network_size)


IPV4_NETWORK_MIN_SIZE = constants.IPV4_NETWORK_MIN_SIZE
# FIXME: This limit is for performance reasons. Remove when refactoring
# for performance tuning was successful.
IPV4_NETWORK_MAX_SIZE = constants.IPV4_NETWORK_MAX_SIZE
IPV4_NETWORK_MIN_NUM_HOSTS = _ComputeIpv4NumHosts(IPV4_NETWORK_MIN_SIZE)
IPV4_NETWORK_MAX_NUM_HOSTS = _ComputeIpv4NumHosts(IPV4_NETWORK_MAX_SIZE)


def GetSystemReservations(net):
  """Returns the addresses of a network that are implicitly reserved.

  These are the network and broadcast addresses for IPv4 and the
  subnet-router anycast address for IPv6. Point-to-point (/31, /127) and
  single address (/32, /128) networks have no such addresses.

  @type net: C{ipaddress.IPv4Network} or C{ipaddress.IPv6Network}
  @rtype: list

  """
  if net.version == 4 and net.prefixlen <= 30:
    return [net.network_address, net.broadcast_address]
  if net.version == 6 and net.prefixlen <= 126:
    return [net.network_address]
  return []


class AddressPool(object):
  """Address pool class, wrapping an C{objects.Network} object.

  This class provides methods to manipulate address pools, backed by
  L{objects.Network} objects.

  """
  FREE = bitarray("0")
  RESERVED = bitarray("1")

  def __init__(self, network):
    """Initialize a new IPv4 address pool from an L{objects.Network} object.

    @type network: L{objects.Network}
    @param network: the network object from which the pool will be generated

    """
    self.network = None
    self.gateway = None
    self.network6 = None
    self.gateway6 = None

    self.net = network

    if self.net.network:
      try:
        self.network = ipaddress.IPv4Network(self.net.network)
      except ValueError as err:
        raise errors.AddressPoolError("Invalid IPv4 subnet '%s': %s" %
                                      (self.net.network, err))
      if self.network.num_addresses > IPV4_NETWORK_MAX_NUM_HOSTS:
        raise errors.AddressPoolError("A big network with %s host(s) is"
                                      " currently not supported. please"
                                      " specify at most a /%s network" %
                                      (str(self.network.num_addresses),
                                       IPV4_NETWORK_MAX_SIZE))

      if self.network.num_addresses < IPV4_NETWORK_MIN_NUM_HOSTS:
        raise errors.AddressPoolError("A network with only %s host(s) is too"
                                      " small, please specify at least a /%s"
                                      " network" %
                                      (str(self.network.num_addresses),
                                       IPV4_NETWORK_MIN_SIZE))
    if self.net.gateway:
      self.gateway = ipaddress.ip_address(self.net.gateway)

    if self.net.network6:
      self.network6 = ipaddress.IPv6Network(self.net.network6)
    if self.net.gateway6:
      self.gateway6 = ipaddress.IPv6Address(self.net.gateway6)

    if self.net.reservations:
      self.reservations = bitarray(self.net.reservations)
    else:
      self.reservations = bitarray(self._GetSize())
      # pylint: disable=E1103
      self.reservations.setall(False)

    if self.net.ext_reservations:
      self.ext_reservations = bitarray(self.net.ext_reservations)
    else:
      self.ext_reservations = bitarray(self._GetSize())
      # pylint: disable=E1103
      self.ext_reservations.setall(False)

    assert len(self.reservations) == self._GetSize()
    assert len(self.ext_reservations) == self._GetSize()

  def Contains(self, address):
    if address is None or self.network is None:
      return False
    addr = ipaddress.ip_address(address)

    return addr in self.network

  def CheckGateway(self, address):
    """Checks whether an address can be used as the IPv4 gateway.

    The gateway must be inside the network, except for /32 networks which
    have no room for it; their gateway may be any on-link IPv4 address.

    @raise errors.AddressPoolError: if the address can't be the gateway

    """
    if self.network is None:
      raise errors.AddressPoolError("Network has no IPv4 subnet, an IPv4"
                                    " gateway can't be set")

    addr = ipaddress.ip_address(address)
    if addr.version != 4:
      raise errors.AddressPoolError("Gateway %s is not an IPv4 address" %
                                    addr)

    if (addr not in self.network and
        self.network.prefixlen != self.network.max_prefixlen):
      raise errors.AddressPoolError("%s does not contain gateway %s" %
                                    (self.network, addr))

  def _GetAddrIndex(self, address):
    if self.network is None:
      raise errors.AddressPoolError("Network has no IPv4 subnet")

    addr = ipaddress.ip_address(address)

    if not addr in self.network:
      raise errors.AddressPoolError("%s does not contain %s" %
                                    (self.network, addr))

    return int(addr) - int(self.network.network_address)

  def Update(self):
    """Write address pools back to the network object.

    """
    if self.network is None:
      self.net.ext_reservations = None
      self.net.reservations = None
      return

    # pylint: disable=E1103
    self.net.ext_reservations = self.ext_reservations.to01()
    self.net.reservations = self.reservations.to01()

  def _Mark(self, address, value=True, external=False):
    idx = self._GetAddrIndex(address)
    if external:
      self.ext_reservations[idx] = value
    else:
      self.reservations[idx] = value
    self.Update()

  def _GetSize(self):
    if self.network is None:
      return 0
    return self.network.num_addresses

  @property
  def all_reservations(self):
    """Return a combined map of internal and external reservations.

    """
    return (self.reservations | self.ext_reservations)

  def CheckGateway6(self):
    """Checks whether the IPv6 gateway fits the IPv6 prefix.

    The gateway must be inside the prefix or a link-local address, except for
    /128 networks which have no room for it; their gateway may be any on-link
    IPv6 address. Without an IPv6 prefix there is nothing to check against.

    @raise errors.AddressPoolError: if the address can't be the gateway

    """
    if self.network6 is None or self.gateway6 is None:
      return

    if not (self.gateway6 in self.network6 or
            self.gateway6.is_link_local or
            self.network6.prefixlen == self.network6.max_prefixlen):
      raise errors.AddressPoolError("%s does not contain gateway %s" %
                                    (self.network6, self.gateway6))

  def Validate(self):
    assert len(self.reservations) == self._GetSize()
    assert len(self.ext_reservations) == self._GetSize()

    if self.gateway is not None:
      assert self.network is not None
      assert (self.gateway in self.network or
              self.network.prefixlen == self.network.max_prefixlen)

    self.CheckGateway6()

  def IsFull(self):
    """Check whether the network is full.

    """
    return self.all_reservations.all()

  def GetReservedCount(self):
    """Get the count of reserved addresses.

    """
    return self.all_reservations.count(True)

  def GetFreeCount(self):
    """Get the count of unused addresses.

    """
    return self.all_reservations.count(False)

  def GetMap(self):
    """Return a textual representation of the network's occupation status.

    """
    return self.all_reservations.to01().replace("1", "X").replace("0", ".")

  def IsReserved(self, address, external=False):
    """Checks if the given IP is reserved.

    """
    idx = self._GetAddrIndex(address)
    if external:
      return self.ext_reservations[idx]
    else:
      return self.reservations[idx]

  def Reserve(self, address, external=False):
    """Mark an address as used.

    """
    if self.IsReserved(address, external):
      if external:
        msg = "IP %s is already externally reserved" % address
      else:
        msg = "IP %s is already used by an instance" % address
      raise errors.AddressPoolError(msg)

    self._Mark(address, external=external)

  def Release(self, address, external=False):
    """Release a given address reservation.

    """
    if not self.IsReserved(address, external):
      if external:
        msg = "IP %s is not externally reserved" % address
      else:
        msg = "IP %s is not used by an instance" % address
      raise errors.AddressPoolError(msg)

    self._Mark(address, value=False, external=external)

  def GetFreeAddress(self):
    """Returns the first available address.

    """
    if self.IsFull():
      raise errors.AddressPoolError("%s is full" % self.network)

    idx = self.all_reservations.index(False)
    address = str(self.network[idx])
    self.Reserve(address)
    return address

  def GenerateFree(self):
    """Returns the first free address of the network.

    @raise errors.AddressPoolError: Pool is full

    """
    idx = self.all_reservations.search(self.FREE, 1)
    if idx:
      return str(self.network[idx[0]])
    else:
      raise errors.AddressPoolError("%s is full" % self.network)

  def GetExternalReservations(self):
    """Returns a list of all externally reserved addresses.

    """
    # pylint: disable=E1103
    idxs = self.ext_reservations.search(self.RESERVED)
    return [str(self.network[idx]) for idx in idxs]

  @classmethod
  def InitializeNetwork(cls, net):
    """Initialize an L{objects.Network} object.

    Reserve the system reservations (see L{GetSystemReservations}) and
    the gateway, if it is inside the network.

    """
    obj = cls(net)
    obj.Update()
    if obj.network is not None:
      for ip in GetSystemReservations(obj.network):
        obj.Reserve(ip, external=True)
    if obj.net.gateway is not None:
      obj.CheckGateway(obj.net.gateway)
      if obj.Contains(obj.net.gateway):
        obj.Reserve(obj.net.gateway, external=True)
    obj.Validate()
    return obj
