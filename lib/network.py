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

Networks don't store which of their addresses are in use. The usage is
derived from the NICs referencing a network (see L{GetUsedAddresses}), its
reserved ranges and the addresses that are implicitly reserved (see
L{GetSystemReservations}).

"""

import collections
import ipaddress
import itertools

from ganeti import constants
from ganeti import errors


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


def GetNicAddresses(nic):
  """Returns the addresses of a NIC with their networks.

  @type nic: L{objects.NIC}
  @rtype: list of tuples
  @return: (network UUID, address) tuples for the primary address, if any,
      and the additional addresses

  """
  result = []
  if nic.ip:
    result.append((nic.network, nic.ip))
  result.extend((entry["network"], entry["ip"])
                for entry in nic.GetAdditional())
  return result


def GetUsedAddresses(net_uuid, instances):
  """Returns the addresses of a network used by NICs.

  Both the primary and the additional addresses of NICs are considered.

  @type net_uuid: string
  @param net_uuid: the UUID of the network
  @type instances: iterable of L{objects.Instance}
  @param instances: the instances to consider
  @rtype: list of strings

  """
  return [address
          for instance in instances
          for nic in instance.nics
          for (network, address) in GetNicAddresses(nic)
          if network == net_uuid]


def ParseReservedIp(value):
  """Parses an address or a range of addresses to reserve.

  @type value: string
  @param value: an address or range, see L{ParseIpRange}, optionally followed
      by C{=kind}, see L{constants.RESERVATION_KINDS}; without a kind, it is
      reserved as L{constants.RESERVATION_EXTERN}
  @rtype: tuple
  @return: (address or range, kind)
  @raise errors.AddressPoolError: if the value is invalid

  """
  (addresses, sep, kind) = value.partition("=")
  if not sep:
    kind = constants.RESERVATION_EXTERN
  if kind not in constants.RESERVATION_KINDS:
    raise errors.AddressPoolError("Invalid reservation kind '%s', must be"
                                  " one of %s" %
                                  (kind, ", ".join(sorted(
                                    constants.RESERVATION_KINDS))))
  ParseIpRange(addresses)
  return (addresses, kind)


def _ParseAddress(address):
  """Parses an IPv4 or IPv6 address.

  @raise errors.AddressPoolError: if the address is invalid

  """
  try:
    return ipaddress.ip_address(address)
  except ValueError as err:
    raise errors.AddressPoolError("Invalid IP address '%s': %s" %
                                  (address, err))


def _RangeKey(rng):
  """Sort key for reserved ranges, IPv4 before IPv6.

  """
  return (rng[0].version, int(rng[0]))


def _FormatRange(start, end):
  """Formats a reserved range, single addresses as such.

  """
  if start == end:
    return str(start)
  return "%s-%s" % (start, end)


def ParseIpRange(value):
  """Parses an address or an inclusive range of addresses.

  @type value: string
  @param value: an IP address, or the first and the last address of a range
      separated by C{-}
  @rtype: tuple
  @return: (first address, last address), which are the same for a single
      address
  @raise errors.AddressPoolError: if the value is invalid

  """
  parts = value.split("-")
  if len(parts) > 2:
    raise errors.AddressPoolError("Invalid IP address range '%s'" % value)
  start = _ParseAddress(parts[0])
  end = _ParseAddress(parts[-1])
  if start.version != end.version:
    raise errors.AddressPoolError("IP address range '%s' mixes IPv4 and IPv6"
                                  " addresses" % value)
  if start > end:
    raise errors.AddressPoolError("The first address of the IP address range"
                                  " '%s' is higher than the last one" % value)
  return (start, end)


def _InRange(addr, start, end):
  """Checks whether an address is inside an inclusive range.

  """
  return addr.version == start.version and start <= addr <= end


def _ExcludeFromRange(start, end, addrs):
  """Splits a range at the given addresses, leaving them out.

  @rtype: list of tuples
  @return: (first address, last address) tuples

  """
  result = []
  low = int(start)
  for addr in sorted(int(addr) for addr in addrs
                     if _InRange(addr, start, end)):
    if low < addr:
      result.append((low, addr - 1))
    low = addr + 1
  if low <= int(end):
    result.append((low, int(end)))
  cls = start.__class__
  return [(cls(first), cls(last)) for (first, last) in result]


def _AddToRanges(ranges, new_start, new_end, kind):
  """Adds an address range to a list of reserved ranges.

  The new range must not overlap any of the ranges. Adjacent ranges are
  merged if they have the same kind.

  @rtype: list of tuples

  """
  result = []
  for rng in sorted(ranges + [(new_start, new_end, kind)], key=_RangeKey):
    if result:
      (prev_start, prev_end, prev_kind) = result[-1]
      (start, end, rng_kind) = rng
      if (prev_start.version == start.version and prev_kind == rng_kind and
          int(prev_end) + 1 == int(start)):
        result[-1] = (prev_start, end, prev_kind)
        continue
    result.append(rng)
  return result


def _RemoveFromRanges(ranges, del_start, del_end):
  """Removes an address range from a list of reserved ranges.

  Ranges that are only partially covered are shortened or split.

  @rtype: list of tuples

  """
  result = []
  for (start, end, kind) in ranges:
    if (start.version != del_start.version or
        end < del_start or del_end < start):
      result.append((start, end, kind))
      continue
    if start < del_start:
      result.append((start, del_start - 1, kind))
    if del_end < end:
      result.append((del_end + 1, end, kind))
  return result


class AddressPool(object):
  """Address pool class, wrapping an C{objects.Network} object.

  This class provides methods to query and manipulate the reservations of a
  network. Which addresses are used by NICs is passed in when creating the
  pool, see L{GetUsedAddresses}.

  """
  def __init__(self, network, used=None):
    """Initialize a new address pool from an L{objects.Network} object.

    @type network: L{objects.Network}
    @param network: the network object from which the pool will be generated
    @type used: iterable of strings
    @param used: the addresses of the network used by NICs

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
    if self.net.gateway:
      self.gateway = _ParseAddress(self.net.gateway)

    if self.net.network6:
      try:
        self.network6 = ipaddress.IPv6Network(self.net.network6)
      except ValueError as err:
        raise errors.AddressPoolError("Invalid IPv6 subnet '%s': %s" %
                                      (self.net.network6, err))
    if self.net.gateway6:
      self.gateway6 = _ParseAddress(self.net.gateway6)

    self.ranges = sorted(((_ParseAddress(start), _ParseAddress(end), kind)
                          for (start, end, kind)
                          in self.net.reserved_ranges or []),
                         key=_RangeKey)

    # addresses reserved as shared may be used by several NICs
    self.used = collections.Counter(_ParseAddress(addr)
                                    for addr in used or [])

  @property
  def prefixes(self):
    """The prefixes of the network, IPv4 first.

    """
    return [prefix for prefix in (self.network, self.network6)
            if prefix is not None]

  def _GetPrefix(self, addr):
    """Returns the prefix containing an address, or C{None}.

    """
    for prefix in self.prefixes:
      if addr.version == prefix.version and addr in prefix:
        return prefix
    return None

  def Contains(self, address):
    """Checks whether an address is inside one of the network's prefixes.

    """
    if address is None:
      return False
    try:
      addr = ipaddress.ip_address(address)
    except ValueError:
      return False
    return self._GetPrefix(addr) is not None

  def CheckGateway(self, address):
    """Checks whether an address can be used as the IPv4 gateway.

    The gateway must be inside the network, except for /32 networks which
    have no room for it; their gateway may be any on-link IPv4 address.

    @raise errors.AddressPoolError: if the address can't be the gateway

    """
    if self.network is None:
      raise errors.AddressPoolError("Network has no IPv4 subnet, an IPv4"
                                    " gateway can't be set")

    addr = _ParseAddress(address)
    if addr.version != 4:
      raise errors.AddressPoolError("Gateway %s is not an IPv4 address" %
                                    addr)

    if (addr not in self.network and
        self.network.prefixlen != self.network.max_prefixlen):
      raise errors.AddressPoolError("%s does not contain gateway %s" %
                                    (self.network, addr))

  def GetSystemReservations(self):
    """Returns the addresses that are implicitly reserved.

    These are the system reservations of the prefixes (see
    L{GetSystemReservations}) and the gateways, if they are inside the
    network.

    @rtype: set

    """
    result = set()
    for prefix in self.prefixes:
      result.update(GetSystemReservations(prefix))
    for gateway in (self.gateway, self.gateway6):
      if gateway is not None and self._GetPrefix(gateway) is not None:
        result.add(gateway)
    return result

  def IsSystemReserved(self, address):
    """Checks whether an address is implicitly reserved.

    """
    return _ParseAddress(address) in self.GetSystemReservations()

  def _GetRangeKind(self, addr):
    for (start, end, kind) in self.ranges:
      if start.version == addr.version and start <= addr <= end:
        return kind
    return None

  def GetReservationKind(self, address):
    """Returns the kind of the reservation of an address, or C{None}.

    """
    return self._GetRangeKind(_ParseAddress(address))

  def IsUsed(self, address):
    """Checks whether an address is used by a NIC.

    """
    return _ParseAddress(address) in self.used

  def GetUseCount(self, address):
    """Returns the number of NICs using an address.

    """
    return self.used[_ParseAddress(address)]

  def IsFree(self, address):
    """Checks whether an address is free.

    """
    addr = _ParseAddress(address)
    return (self._GetPrefix(addr) is not None and
            addr not in self.GetSystemReservations() and
            self._GetRangeKind(addr) is None and
            addr not in self.used)

  def Update(self):
    """Write the reserved ranges back to the network object.

    """
    self.net.reserved_ranges = [[str(start), str(end), kind]
                                for (start, end, kind) in self.ranges]

  def _ParseRange(self, value):
    """Parses an address or range, which must be inside one of the prefixes.

    @rtype: tuple
    @return: (first address, last address)

    """
    (start, end) = ParseIpRange(value)
    prefix = self._GetPrefix(start)
    if prefix is None or end not in prefix:
      raise errors.AddressPoolError("IP %s is not inside the network" %
                                    _FormatRange(start, end))
    return (start, end)

  def _GetPieces(self, start, end):
    """Returns the parts of a range that can be reserved or released.

    Implicitly reserved addresses are always reserved, so ranges leave them
    out. Naming one as a single address is an error.

    """
    implicit = self.GetSystemReservations()
    if start == end and start in implicit:
      raise errors.AddressPoolError("IP %s is reserved by the system" % start)
    return _ExcludeFromRange(start, end, implicit)

  def _GetUsedIn(self, pieces):
    """Returns the addresses used by NICs that are in any of some ranges.

    """
    return sorted(addr for addr in self.used
                  if any(_InRange(addr, start, end)
                         for (start, end) in pieces))

  def Reserve(self, value, kind=constants.RESERVATION_EXTERN):
    """Reserves an address or a range, or changes the kind of a reservation.

    An address used by NICs can be reserved as
    L{constants.RESERVATION_SHARED}, but not as
    L{constants.RESERVATION_EXTERN}.

    Implicitly reserved addresses inside a range are skipped. Otherwise a
    range is reserved as a whole or not at all.

    @type value: string
    @param value: address or range, see L{ParseIpRange}

    """
    (start, end) = self._ParseRange(value)
    pieces = self._GetPieces(start, end)

    if start == end and self._GetRangeKind(start) == kind:
      raise errors.AddressPoolError("IP %s is already reserved as %s" %
                                    (start, kind))

    used = self._GetUsedIn(pieces)
    if used and kind == constants.RESERVATION_EXTERN:
      raise errors.AddressPoolError("IP %s is used by %d instance NIC(s)" %
                                    (", ".join(map(str, used)),
                                     sum(self.used[addr] for addr in used)))

    # never expand ranges to single addresses, they can cover a whole /64
    for (first, last) in pieces:
      self.ranges = _RemoveFromRanges(self.ranges, first, last)
      self.ranges = _AddToRanges(self.ranges, first, last, kind)
    self.Update()

  def Release(self, value):
    """Releases the reservations of an address or a range of addresses.

    Addresses inside a range that are implicitly reserved or not reserved
    at all are skipped.

    A shared reservation can't be released while more than one NIC uses the
    address; if exactly one NIC uses it, it becomes an ordinary address in
    use by that NIC. Otherwise a range is released as a whole or not at all.

    @type value: string
    @param value: address or range, see L{ParseIpRange}

    """
    (start, end) = self._ParseRange(value)
    pieces = self._GetPieces(start, end)

    for addr in self._GetUsedIn(pieces):
      if (self.used[addr] > 1 and
          self._GetRangeKind(addr) == constants.RESERVATION_SHARED):
        raise errors.AddressPoolError("Shared IP %s is used by %d instance"
                                      " NICs" % (addr, self.used[addr]))

    ranges = self.ranges
    for (first, last) in pieces:
      ranges = _RemoveFromRanges(ranges, first, last)
    if ranges == self.ranges:
      raise errors.AddressPoolError("IP %s is not reserved" %
                                    _FormatRange(start, end))

    self.ranges = ranges
    self.Update()

  def _GetNonFreeCount(self, prefix):
    """Returns the number of addresses of a prefix that aren't free.

    """
    low = int(prefix.network_address)
    high = int(prefix.broadcast_address)
    count = 0
    for (start, end, _) in self.ranges:
      if start.version == prefix.version:
        count += max(0, min(high, int(end)) - max(low, int(start)) + 1)

    for addr in self.GetSystemReservations() | set(self.used):
      if (addr.version == prefix.version and addr in prefix and
          self._GetRangeKind(addr) is None):
        count += 1
    return count

  def GetReservedCount(self):
    """Get the count of addresses that aren't free.

    """
    return sum(self._GetNonFreeCount(prefix) for prefix in self.prefixes)

  def GetFreeCount(self):
    """Get the count of free addresses.

    """
    return sum(prefix.num_addresses - self._GetNonFreeCount(prefix)
               for prefix in self.prefixes)

  def IsFull(self):
    """Check whether the network is full.

    """
    return self.GetFreeCount() == 0

  def IterMap(self, prefix, width=64):
    """Generates the usage map of a prefix line by line.

    Only one line is held in memory at a time, so this can be used for
    prefixes of any size. The number of lines grows with the prefix, though.

    @type prefix: C{ipaddress.IPv4Network} or C{ipaddress.IPv6Network}
    @type width: int
    @param width: the number of addresses per line
    @rtype: generator of tuples
    @return: (offset of the first address, line) tuples; free addresses are
        represented by C{.}, all others by C{X}

    """
    base = int(prefix.network_address)
    size = prefix.num_addresses
    taken = [(int(start) - base, int(end) - base)
             for (start, end, _) in self.ranges
             if start.version == prefix.version]
    taken.extend((int(addr) - base, int(addr) - base)
                 for addr in self.GetSystemReservations() | set(self.used)
                 if addr.version == prefix.version)
    taken.sort()

    idx = 0
    offset = 0
    while offset < size:
      length = min(width, size - offset)
      line = ["."] * length
      # skip the ranges ending before this line
      while idx < len(taken) and taken[idx][1] < offset:
        idx += 1
      for (start, end) in itertools.islice(taken, idx, None):
        if start >= offset + length:
          break
        for pos in range(max(start, offset), min(end, offset + length - 1) + 1):
          line[pos - offset] = "X"
      yield (offset, "".join(line))
      offset += length

  def GetMap(self, prefix):
    """Returns the usage map of a prefix as a string.

    It is only computed for prefixes of at most
    L{constants.NETWORK_MAP_MAX_SIZE} addresses.

    @rtype: string or None

    """
    if prefix is None or prefix.num_addresses > constants.NETWORK_MAP_MAX_SIZE:
      return None
    return "".join(line for (_, line) in self.IterMap(prefix))

  def GenerateFree(self):
    """Returns the first free address of the network.

    The address is taken from the IPv4 prefix, or the IPv6 prefix if there
    is no IPv4 one. Reserved ranges are skipped as a whole, so this doesn't
    depend on the size of the prefix.

    @raise errors.AddressPoolError: Pool is full

    """
    if not self.prefixes:
      raise errors.AddressPoolError("Network has no subnet")
    prefix = self.prefixes[0]

    taken = frozenset(int(addr)
                      for addr in self.GetSystemReservations() | set(self.used)
                      if addr.version == prefix.version)
    ranges = [(int(start), int(end))
              for (start, end, _) in self.ranges
              if start.version == prefix.version]

    current = int(prefix.network_address)
    last = int(prefix.broadcast_address)
    idx = 0
    while current <= last:
      while idx < len(ranges) and ranges[idx][1] < current:
        idx += 1
      if idx < len(ranges) and ranges[idx][0] <= current:
        current = ranges[idx][1] + 1
      elif current in taken:
        current += 1
      else:
        return str(prefix.network_address.__class__(current))

    raise errors.AddressPoolError("%s is full" % prefix)

  def GetReservations(self, kind):
    """Returns the reserved ranges of a kind, formatted as strings.

    """
    return [_FormatRange(start, end)
            for (start, end, range_kind) in self.ranges
            if range_kind == kind]

  def GetExternalReservations(self):
    """Returns the externally reserved ranges, formatted as strings.

    """
    return self.GetReservations(constants.RESERVATION_EXTERN)

  def CheckAddressesInNetwork(self):
    """Checks that all reservations and used addresses are in the network.

    @raise errors.AddressPoolError: if an address is outside of the network

    """
    for (start, end, _) in self.ranges:
      if self._GetPrefix(start) is None or self._GetPrefix(end) is None:
        raise errors.AddressPoolError("Reserved IPs %s are not inside the"
                                      " network" % _FormatRange(start, end))
    for addr in sorted(self.used, key=lambda a: (a.version, int(a))):
      if self._GetPrefix(addr) is None:
        raise errors.AddressPoolError("IP %s used by an instance is not"
                                      " inside the network" % addr)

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
    if self.gateway is not None:
      assert self.network is not None
      assert (self.gateway in self.network or
              self.network.prefixlen == self.network.max_prefixlen)

    self.CheckGateway6()

    for (start, end, _) in self.ranges:
      assert self._GetPrefix(start) is not None
      assert self._GetPrefix(end) is not None

  @classmethod
  def InitializeNetwork(cls, net):
    """Initialize an L{objects.Network} object.

    Checks the prefixes and the gateway. The system reservations (see
    L{GetSystemReservations}) and the gateway are reserved implicitly.

    """
    obj = cls(net)
    obj.Update()
    if obj.net.gateway is not None:
      obj.CheckGateway(obj.net.gateway)
    obj.Validate()
    return obj
