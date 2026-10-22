#!/usr/bin/python3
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


"""Tests for LUNetwork*

"""

from ganeti import constants
from ganeti import opcodes

from testsupport import *

import testutils


def _Extern(start, end=None):
  return [start, end or start, constants.RESERVATION_EXTERN]


def _Shared(start, end=None):
  return [start, end or start, constants.RESERVATION_SHARED]


class TestLUNetworkAdd(CmdlibTestCase):
  def _GetNetwork(self, name):
    return self.cfg.GetNetwork(self.cfg.LookupNetwork(name))

  def testAddIpv6Only(self):
    op = opcodes.OpNetworkAdd(network_name="net6",
                              network6="2001:db8::/64",
                              add_reserved_ips=["2001:db8::5"],
                              conflicts_check=False)
    self.ExecOpCode(op)

    net = self._GetNetwork("net6")
    self.assertEqual(net.network, None)
    self.assertEqual(net.reserved_ranges, [_Extern("2001:db8::5")])

  def testAddMixedReservations(self):
    op = opcodes.OpNetworkAdd(network_name="net",
                              network="192.0.2.0/24",
                              gateway="192.0.2.1",
                              network6="2001:db8::/64",
                              add_reserved_ips=["2001:db8::5",
                                                "192.0.2.11",
                                                "192.0.2.10"],
                              conflicts_check=False)
    self.ExecOpCode(op)

    net = self._GetNetwork("net")
    self.assertEqual(net.reserved_ranges,
                     [_Extern("192.0.2.10", "192.0.2.11"),
                      _Extern("2001:db8::5")])

  def testAddReservationOutsideNetwork(self):
    op = opcodes.OpNetworkAdd(network_name="net",
                              network="192.0.2.0/24",
                              add_reserved_ips=["2001:db8::5"],
                              conflicts_check=False)
    self.ExecOpCodeExpectOpExecError(op, "not inside the network")

  def testAddLayer3(self):
    op = opcodes.OpNetworkAdd(network_name="l3",
                              network6="2001:db8::/64",
                              network_type=constants.NETWORK_TYPE_LAYER3,
                              conflicts_check=False)
    self.ExecOpCode(op)
    self.assertEqual(self._GetNetwork("l3").type, constants.NETWORK_TYPE_LAYER3)

  def testAddDefaultType(self):
    op = opcodes.OpNetworkAdd(network_name="net", conflicts_check=False)
    self.ExecOpCode(op)
    self.assertEqual(self._GetNetwork("net").type,
                     constants.NETWORK_TYPE_LAYER2_LAYER3)

  def testAddLayer3WithMacPrefix(self):
    op = opcodes.OpNetworkAdd(network_name="l3",
                              network6="2001:db8::/64",
                              mac_prefix="aa:00:00",
                              network_type=constants.NETWORK_TYPE_LAYER3,
                              conflicts_check=False)
    self.ExecOpCodeExpectOpPrereqError(op, "can't have a MAC prefix")

  def testAddGatewayWithoutSubnet(self):
    op = opcodes.OpNetworkAdd(network_name="net",
                              network6="2001:db8::/64",
                              gateway="192.0.2.1",
                              conflicts_check=False)
    self.ExecOpCodeExpectOpPrereqError(op, "requires an IPv4 subnet")


class TestLUNetworkSetParams(CmdlibTestCase):
  def setUp(self):
    super(TestLUNetworkSetParams, self).setUp()

    self.net = self.cfg.AddNewNetwork(network="192.0.2.0/24",
                                      gateway="192.0.2.1",
                                      network6="2001:db8::/64")
    self.cfg.AddNewInstance(nics=[
      self.cfg.CreateNic(network=self.net, ip="192.0.2.20"),
      self.cfg.CreateNic(network=self.net, ip="2001:db8::20"),
      ])
    self.op = opcodes.OpNetworkSetParams(network_name=self.net.name)

  def testReserveAndRelease(self):
    op = self.CopyOpCode(self.op,
                         add_reserved_ips=["192.0.2.5", "192.0.2.6",
                                           "2001:db8::5"])
    self.ExecOpCode(op)
    self.assertEqual(self.net.reserved_ranges,
                     [_Extern("192.0.2.5", "192.0.2.6"),
                      _Extern("2001:db8::5")])

    op = self.CopyOpCode(self.op, remove_reserved_ips=["192.0.2.5",
                                                       "2001:db8::5"])
    self.ExecOpCode(op)
    self.assertEqual(self.net.reserved_ranges, [_Extern("192.0.2.6")])

  def testReserveAndReleaseRanges(self):
    op = self.CopyOpCode(self.op,
                         add_reserved_ips=["192.0.2.0-192.0.2.9",
                                           "2001:db8::100-2001:db8::1ff"])
    self.ExecOpCode(op)
    self.assertEqual(self.net.reserved_ranges,
                     [_Extern("192.0.2.2", "192.0.2.9"),
                      _Extern("2001:db8::100", "2001:db8::1ff")])

    op = self.CopyOpCode(self.op,
                         remove_reserved_ips=["192.0.2.0-192.0.2.7",
                                              "2001:db8::110-2001:db8::1ff"])
    self.ExecOpCode(op)
    self.assertEqual(self.net.reserved_ranges,
                     [_Extern("192.0.2.8", "192.0.2.9"),
                      _Extern("2001:db8::100", "2001:db8::10f")])

  def testReserveRangeUsedAddress(self):
    op = self.CopyOpCode(self.op,
                         add_reserved_ips=["192.0.2.10-192.0.2.30",
                                           "192.0.2.40"])
    self.ExecOpCode(op)
    self.mcpu.assertLogContainsRegex("192.0.2.20 is used by 1 instance NIC")
    self.assertEqual(self.net.reserved_ranges, [_Extern("192.0.2.40")])

  def testReleaseGateway(self):
    op = self.CopyOpCode(self.op, remove_reserved_ips=["192.0.2.1"])
    self.ExecOpCode(op)
    self.mcpu.assertLogContainsRegex("192.0.2.1 is reserved by the system")

  def testUnsetGateway(self):
    op = self.CopyOpCode(self.op, gateway=constants.VALUE_NONE,
                         gateway6=constants.VALUE_NONE)
    self.ExecOpCode(op)
    self.assertEqual(self.net.gateway, None)
    self.assertEqual(self.net.gateway6, None)

  def testRemoveNetwork6Used(self):
    op = self.CopyOpCode(self.op, network6=constants.VALUE_NONE)
    self.ExecOpCodeExpectOpPrereqError(op, "2001:db8::20 used by an instance")

  def testRemoveNetwork6KeepsGateway6(self):
    self.cfg.RemoveInstance(self.cfg.GetInstanceList()[0])
    self.net.gateway6 = "2001:db8::1"
    op = self.CopyOpCode(self.op, network6=constants.VALUE_NONE)
    self.ExecOpCode(op)
    self.assertEqual(self.net.network6, None)
    self.assertEqual(self.net.gateway6, "2001:db8::1")

  def testChangeNetwork6Gateway6Outside(self):
    self.cfg.RemoveInstance(self.cfg.GetInstanceList()[0])
    self.net.gateway6 = "2001:db8::1"
    op = self.CopyOpCode(self.op, network6="2001:db8:1::/64")
    self.ExecOpCodeExpectOpPrereqError(op, "does not contain gateway")

  def testReserveKinds(self):
    op = self.CopyOpCode(self.op,
                         add_reserved_ips=["192.0.2.5=shared",
                                           "192.0.2.6=extern",
                                           "192.0.2.7",
                                           "2001:db8::5=shared"])
    self.ExecOpCode(op)
    self.assertEqual(self.net.reserved_ranges,
                     [_Shared("192.0.2.5"),
                      _Extern("192.0.2.6", "192.0.2.7"),
                      _Shared("2001:db8::5")])

    # changing the kind
    op = self.CopyOpCode(self.op, add_reserved_ips=["192.0.2.5"])
    self.ExecOpCode(op)
    self.assertEqual(self.net.reserved_ranges,
                     [_Extern("192.0.2.5", "192.0.2.7"),
                      _Shared("2001:db8::5")])

  def testReserveRangeKinds(self):
    op = self.CopyOpCode(self.op,
                         add_reserved_ips=["192.0.2.10-192.0.2.30=shared",
                                           "192.0.2.12-192.0.2.13=extern",
                                           "192.0.2.15-192.0.2.25=extern"])
    self.ExecOpCode(op)
    # the last range contains an address used by an instance
    self.mcpu.assertLogContainsRegex("192.0.2.20 is used by 1 instance NIC")
    self.assertEqual(self.net.reserved_ranges,
                     [_Shared("192.0.2.10", "192.0.2.11"),
                      _Extern("192.0.2.12", "192.0.2.13"),
                      _Shared("192.0.2.14", "192.0.2.30")])

  def testReserveUsedAddressShared(self):
    op = self.CopyOpCode(self.op, add_reserved_ips=["2001:db8::20=shared"])
    self.ExecOpCode(op)
    self.assertEqual(self.net.reserved_ranges, [_Shared("2001:db8::20")])

  def testReleaseSharedUsedTwice(self):
    self.net.reserved_ranges = [_Shared("2001:db8::20")]
    self.cfg.AddNewInstance(nics=[
      self.cfg.CreateNic(network=self.net, ip="2001:db8::20")])
    op = self.CopyOpCode(self.op, remove_reserved_ips=["2001:db8::20"])
    self.ExecOpCode(op)
    self.mcpu.assertLogContainsRegex("is used by 2 instance NICs")
    self.assertEqual(self.net.reserved_ranges, [_Shared("2001:db8::20")])

  def testReleaseSharedUsedOnce(self):
    self.net.reserved_ranges = [_Shared("2001:db8::20")]
    op = self.CopyOpCode(self.op, remove_reserved_ips=["2001:db8::20"])
    self.ExecOpCode(op)
    self.assertEqual(self.net.reserved_ranges, [])

  def testReserveUsedAddress(self):
    op = self.CopyOpCode(self.op, add_reserved_ips=["2001:db8::20"])
    self.ExecOpCode(op)
    self.mcpu.assertLogContainsRegex("is used by 1 instance NIC")
    self.assertEqual(self.net.reserved_ranges, [])

  def testGatewayUsedByInstance(self):
    op = self.CopyOpCode(self.op, gateway="192.0.2.20")
    self.ExecOpCodeExpectOpPrereqError(op, "used by an instance")

  def testGatewayOutsideNetwork(self):
    op = self.CopyOpCode(self.op, gateway="198.51.100.1")
    self.ExecOpCodeExpectOpPrereqError(op, "does not contain gateway")

  def testChangeNetwork6Used(self):
    op = self.CopyOpCode(self.op, network6="2001:db8:1::/64")
    self.ExecOpCodeExpectOpPrereqError(
      op, "IP 2001:db8::20 used by an instance is not inside the network")

  def testChangeNetwork6Reserved(self):
    self.net.reserved_ranges = [_Extern("2001:db8::1:0:0:5")]
    op = self.CopyOpCode(self.op, network6="2001:db8::/80")
    self.ExecOpCodeExpectOpPrereqError(
      op, "Reserved IPs 2001:db8::1:0:0:5 are not inside the network")

  def testChangeNetwork6AndReserve(self):
    self.cfg.RemoveInstance(self.cfg.GetInstanceList()[0])
    op = self.CopyOpCode(self.op, network6="2001:db8:1::/64",
                         add_reserved_ips=["2001:db8:1::5"])
    self.ExecOpCode(op)
    self.assertEqual(self.net.network6, "2001:db8:1::/64")
    self.assertEqual(self.net.reserved_ranges, [_Extern("2001:db8:1::5")])


class TestLUNetworkLayer3(CmdlibTestCase):
  def setUp(self):
    super(TestLUNetworkLayer3, self).setUp()

    self.l3 = self.cfg.AddNewNetwork(network="203.0.113.0/24",
                                     network6="2001:db8::/64",
                                     net_type=constants.NETWORK_TYPE_LAYER3)

  def _AddUser(self):
    return self.cfg.AddNewInstance(nics=[
      self.cfg.CreateNic(additional=[(self.l3, "2001:db8::5")])])

  def testChangeType(self):
    op = opcodes.OpNetworkSetParams(
      network_name=self.l3.name,
      network_type=constants.NETWORK_TYPE_LAYER2_LAYER3)
    self.ExecOpCode(op)
    self.assertEqual(self.l3.type, constants.NETWORK_TYPE_LAYER2_LAYER3)

  def testChangeTypeToLayer3(self):
    net = self.cfg.AddNewNetwork(network="192.0.2.0/24",
                                 mac_prefix="aa:00:00")
    op = opcodes.OpNetworkSetParams(network_name=net.name,
                                    network_type=constants.NETWORK_TYPE_LAYER3)
    self.ExecOpCodeExpectOpPrereqError(op, "can't have a MAC prefix")

    op = self.CopyOpCode(op, mac_prefix=constants.VALUE_NONE)
    self.ExecOpCode(op)
    self.assertEqual(net.type, constants.NETWORK_TYPE_LAYER3)
    self.assertEqual(net.mac_prefix, None)

  def testChangeTypeUsed(self):
    self._AddUser()
    op = opcodes.OpNetworkSetParams(
      network_name=self.l3.name,
      network_type=constants.NETWORK_TYPE_LAYER2_LAYER3)
    self.ExecOpCodeExpectOpPrereqError(op, "while it is used by instances")

  def testChangeTypeConnected(self):
    self.cfg.ConnectNetworkToGroup(self.l3, self.group, netparams={})
    op = opcodes.OpNetworkSetParams(
      network_name=self.l3.name,
      network_type=constants.NETWORK_TYPE_LAYER2_LAYER3)
    self.ExecOpCodeExpectOpPrereqError(
      op, "while it is connected to node groups")

  def testSetMacPrefix(self):
    op = opcodes.OpNetworkSetParams(network_name=self.l3.name,
                                    mac_prefix="aa:00:00")
    self.ExecOpCodeExpectOpPrereqError(op, "can't have a MAC prefix")

  def testConnect(self):
    op = opcodes.OpNetworkConnect(network_name=self.l3.name,
                                  group_name=self.group.name,
                                  conflicts_check=False)
    self.ExecOpCode(op)
    self.assertEqual(self.group.networks[self.l3.uuid], {})

  def testConnectWithNicParams(self):
    op = opcodes.OpNetworkConnect(network_name=self.l3.name,
                                  group_name=self.group.name,
                                  network_mode=constants.NIC_MODE_ROUTED,
                                  network_link="rt",
                                  conflicts_check=False)
    self.ExecOpCodeExpectOpPrereqError(op, "can't be connected with NIC")

  def testConnectLayer2Defaults(self):
    net = self.cfg.AddNewNetwork()
    op = opcodes.OpNetworkConnect(network_name=net.name,
                                  group_name=self.group.name,
                                  conflicts_check=False)
    self.ExecOpCode(op)
    self.assertEqual(self.group.networks[net.uuid], {
      constants.NIC_MODE: constants.NICC_DEFAULTS[constants.NIC_MODE],
      constants.NIC_LINK: constants.NICC_DEFAULTS[constants.NIC_LINK],
      constants.NIC_VLAN: "",
      })

  def testRemoveUsed(self):
    inst = self._AddUser()
    op = opcodes.OpNetworkRemove(network_name=self.l3.name)
    self.ExecOpCodeExpectOpPrereqError(
      op, "still used by the following instances: %s" % inst.name)

  def testDisconnectUsed(self):
    self.cfg.ConnectNetworkToGroup(self.l3, self.group, netparams={})
    self._AddUser()
    op = opcodes.OpNetworkDisconnect(network_name=self.l3.name,
                                     group_name=self.group.name)
    self.ExecOpCodeExpectOpPrereqError(op, "Conflicting IP addresses found")


if __name__ == "__main__":
  testutils.GanetiTestProgram()
