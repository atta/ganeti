#
#

# Copyright (C) 2011, 2012, 2013 Google Inc.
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

"""IP pool related commands"""

# pylint: disable=W0401,W0614
# W0401: Wildcard import ganeti.cli
# W0614: Unused import %s from wildcard import (since we need cli)

import textwrap
import itertools

from ganeti.cli import *
from ganeti import constants
from ganeti import network
from ganeti import objects
from ganeti import opcodes
from ganeti import utils


#: default list of fields for L{ListNetworks}
_LIST_DEF_FIELDS = ["name", "type", "network", "gateway",
                    "mac_prefix", "group_list", "tags"]


#: number of addresses per line of the usage map
_MAP_WIDTH = 64


def _HandleReservedIPs(ips):
  if ips is None:
    return None
  elif not ips:
    return []
  else:
    return utils.UnescapeAndSplit(ips, sep=",")


def AddNetwork(opts, args):
  """Add a network to the cluster.

  @param opts: the command line options selected by the user
  @type args: list
  @param args: a list of length 1 with the network name to create
  @rtype: int
  @return: the desired exit code

  """
  (network_name, ) = args

  if opts.tags is not None:
    tags = opts.tags.split(",")
  else:
    tags = []

  reserved_ips = _HandleReservedIPs(opts.add_reserved_ips)

  op = opcodes.OpNetworkAdd(network_name=network_name,
                            gateway=opts.gateway,
                            network=opts.network,
                            gateway6=opts.gateway6,
                            network6=opts.network6,
                            mac_prefix=opts.mac_prefix,
                            network_type=opts.network_type,
                            add_reserved_ips=reserved_ips,
                            conflicts_check=opts.conflicts_check,
                            tags=tags)
  SubmitOrSend(op, opts)


def _GetDefaultGroups(cl, groups):
  """Gets list of groups to operate on.

  If C{groups} doesn't contain groups, a list of all groups in the cluster is
  returned.

  @type cl: L{luxi.Client}
  @type groups: list
  @rtype: list

  """
  if groups:
    return groups

  return list(itertools.chain(*cl.QueryGroups([], ["uuid"], False)))


def ConnectNetwork(opts, args):
  """Map a network to a node group.

  @param opts: the command line options selected by the user
  @type args: list
  @param args: Network, mode, physlink and node groups
  @rtype: int
  @return: the desired exit code

  """
  cl = GetClient()

  network = args[0]
  # Defaults are filled in by the master, as networks of type layer3 are
  # connected without NIC parameters
  nicparams = opts.nicparams

  groups = _GetDefaultGroups(cl, args[1:])

  # TODO: Change logic to support "--submit"
  for group in groups:
    op = opcodes.OpNetworkConnect(
      group_name=group,
      network_name=network,
      network_mode=nicparams.get(constants.NIC_MODE),
      network_link=nicparams.get(constants.NIC_LINK),
      network_vlan=nicparams.get(constants.NIC_VLAN, ""),
      conflicts_check=opts.conflicts_check)
    SubmitOpCode(op, opts=opts, cl=cl)


def DisconnectNetwork(opts, args):
  """Unmap a network from a node group.

  @param opts: the command line options selected by the user
  @type args: list
  @param args: Network and node groups
  @rtype: int
  @return: the desired exit code

  """
  cl = GetClient()

  (network, ) = args[:1]
  groups = _GetDefaultGroups(cl, args[1:])

  # TODO: Change logic to support "--submit"
  for group in groups:
    op = opcodes.OpNetworkDisconnect(group_name=group,
                                     network_name=network)
    SubmitOpCode(op, opts=opts, cl=cl)


def ListNetworks(opts, args):
  """List Ip pools and their properties.

  @param opts: the command line options selected by the user
  @type args: list
  @param args: networks to list, or empty for all
  @rtype: int
  @return: the desired exit code

  """
  desired_fields = ParseFields(opts.output, _LIST_DEF_FIELDS)
  fmtoverride = {
    "group_list":
      (lambda data:
        utils.CommaJoin("%s (%s, %s, %s)" % (name, mode, link, vlan)
                        for (name, mode, link, vlan) in data),
       False),
    "inst_list": (",".join, False),
    "tags": (",".join, False),
    }

  cl = GetClient()
  return GenericList(constants.QR_NETWORK, desired_fields, args, None,
                     opts.separator, not opts.no_headers,
                     verbose=opts.verbose, format_override=fmtoverride,
                     cl=cl)


def ListNetworkFields(opts, args):
  """List network fields.

  @param opts: the command line options selected by the user
  @type args: list
  @param args: fields to list, or empty for all
  @rtype: int
  @return: the desired exit code

  """
  cl = GetClient()

  return GenericListFields(constants.QR_NETWORK, args, opts.separator,
                           not opts.no_headers, cl=cl)


def _GetNetworkAddresses(cl, net_uuid, net_name, instances):
  """Returns the addresses of a network used by instances.

  @type cl: L{luxi.Client}
  @type net_uuid: string
  @param net_uuid: the UUID of the network
  @type net_name: string
  @param net_name: the name of the network
  @type instances: list
  @param instances: the names of the instances using the network
  @rtype: list of tuples
  @return: (instance name, list of (NIC index, address, additional)) tuples;
      the address is C{None} for NICs without one, C{additional} tells whether
      it is an additional address of the NIC

  """
  if not instances:
    return []

  result = []
  for (name, ips, nets, additionals) in \
      cl.QueryInstances(instances, ["name", "nic.ips", "nic.networks",
                                    "nic.additionals"],
                        use_locking=False):
    addresses = []
    for (idx, (ip, net, additional)) in enumerate(zip(ips, nets, additionals)):
      if net == net_uuid:
        addresses.append((idx, ip, False))
      addresses.extend((idx, address, True)
                       for (add_net, address) in additional
                       if add_net == net_name)
    result.append((name, addresses))
  return result


def _ParseReservations(value, kind):
  """Converts a reservations query field to reserved ranges.

  """
  return [[str(start), str(end), kind]
          for (start, end) in map(network.ParseIpRange,
                                  filter(None, (value or "").split(", ")))]


def _ShowUsageMap(title, subnet, mapping, pool, prefix, force):
  """Shows the usage map of a subnet.

  @type title: string
  @param title: heading of the map
  @param subnet: the subnet, C{None} if the network doesn't have one
  @type mapping: string or None
  @param mapping: the map, C{None} if the subnet is too large
  @type pool: L{network.AddressPool}
  @param pool: used to generate the map if C{mapping} is not available
  @param prefix: the prefix of C{pool} the map is generated for
  @type force: boolean
  @param force: whether to show the map of large subnets

  """
  if not subnet:
    return

  if mapping is not None:
    lines = ((idx, mapping[idx:idx + _MAP_WIDTH])
             for idx in range(0, len(mapping), _MAP_WIDTH))
  elif force:
    lines = pool.IterMap(prefix, width=_MAP_WIDTH)
  else:
    ToStdout("  %s: not shown, %s has more than %d addresses (use --force to"
             " show it anyway, which can take very long)", title, subnet,
             constants.NETWORK_MAP_MAX_SIZE)
    return

  ToStdout("  %s:", title)
  for (idx, line) in lines:
    ToStdout("     %s %s %d", str(idx).rjust(4), line.ljust(_MAP_WIDTH),
             idx + _MAP_WIDTH - 1)
  ToStdout("         (X) used    (.) free")


def ShowNetworkConfig(opts, args):
  """Show network information.

  @param opts: the command line options selected by the user
  @type args: list
  @param args: should either be an empty list, in which case
      we show information about all nodes, or should contain
      a list of networks (names or UUIDs) to be queried for information
  @rtype: int
  @return: the desired exit code

  """
  cl = GetClient()
  result = cl.QueryNetworks(fields=["name", "type", "network", "gateway",
                                    "network6", "gateway6",
                                    "mac_prefix",
                                    "free_count", "reserved_count",
                                    "map", "map6", "group_list", "inst_list",
                                    "external_reservations",
                                    "shared_reservations",
                                    "serial_no", "uuid"],
                            names=args, use_locking=False)

  for (name, net_type, subnet, gateway, subnet6, gateway6,
       mac_prefix, free_count, reserved_count,
       mapping, mapping6, group_list, instances, ext_res, shared_res, serial,
       uuid) in result:
    size = free_count + reserved_count
    addresses = _GetNetworkAddresses(cl, uuid, name, instances)

    ToStdout("Network name: %s", name)
    ToStdout("UUID: %s", uuid)
    ToStdout("Serial number: %d", serial)
    ToStdout("  Type: %s", net_type)
    ToStdout("  Subnet: %s", subnet)
    ToStdout("  Gateway: %s", gateway)
    ToStdout("  IPv6 Subnet: %s", subnet6)
    ToStdout("  IPv6 Gateway: %s", gateway6)
    ToStdout("  Mac Prefix: %s", mac_prefix)
    if size:
      ToStdout("  Size: %d", size)
      ToStdout("  Free: %d (%.2f%%)", free_count,
               100 * float(free_count) / float(size))

    # only used for the maps the master doesn't provide
    ranges = (_ParseReservations(ext_res, constants.RESERVATION_EXTERN) +
              _ParseReservations(shared_res, constants.RESERVATION_SHARED))
    pool = network.AddressPool(
      objects.Network(name=name, network=subnet, gateway=gateway,
                      network6=subnet6, gateway6=gateway6,
                      reserved_ranges=ranges),
      used=[ip for (_, nics) in addresses for (_, ip, _) in nics if ip])
    _ShowUsageMap("Usage map", subnet, mapping, pool, pool.network,
                  opts.force)
    _ShowUsageMap("IPv6 usage map", subnet6, mapping6, pool, pool.network6,
                  opts.force)

    if ext_res:
      ToStdout("  externally reserved IPs:")
      for line in textwrap.wrap(ext_res, width=64):
        ToStdout("    %s" % line)

    if shared_res:
      ToStdout("  shared IPs:")
      for line in textwrap.wrap(shared_res, width=64):
        ToStdout("    %s" % line)

    if group_list:
      ToStdout("  connected to node groups:")
      for group, nic_mode, nic_link, nic_vlan in group_list:
        ToStdout("    %s (mode:%s link:%s vlan:%s)",
                 group, nic_mode, nic_link, nic_vlan)
    else:
      ToStdout("  not connected to any node group")

    if addresses:
      ToStdout("  used by %d instances:", len(addresses))
      for (inst_name, nics) in addresses:
        ToStdout("    %s: %s", inst_name,
                 ", ".join("%d:%s%s" % (idx, ip,
                                        " (additional)" if additional else "")
                           for (idx, ip, additional) in nics))
    else:
      ToStdout("  not used by any instances")


def SetNetworkParams(opts, args):
  """Modifies an IP address pool's parameters.

  @param opts: the command line options selected by the user
  @type args: list
  @param args: should contain only one element, the node group name

  @rtype: int
  @return: the desired exit code

  """
  # TODO: add "network": opts.network,
  all_changes = {
    "gateway": opts.gateway,
    "add_reserved_ips": _HandleReservedIPs(opts.add_reserved_ips),
    "remove_reserved_ips": _HandleReservedIPs(opts.remove_reserved_ips),
    "mac_prefix": opts.mac_prefix,
    "gateway6": opts.gateway6,
    "network6": opts.network6,
    "network_type": opts.network_type,
  }

  if list(all_changes.values()).count(None) == len(all_changes):
    ToStderr("Please give at least one of the parameters.")
    return 1

  op = opcodes.OpNetworkSetParams(network_name=args[0], **all_changes)

  # TODO: add feedback to user, e.g. list the modifications
  SubmitOrSend(op, opts)


def RemoveNetwork(opts, args):
  """Remove an IP address pool from the cluster.

  @param opts: the command line options selected by the user
  @type args: list
  @param args: a list of length 1 with the id of the IP address pool to remove
  @rtype: int
  @return: the desired exit code

  """
  (network_name,) = args
  op = opcodes.OpNetworkRemove(network_name=network_name, force=opts.force)
  SubmitOrSend(op, opts)


def RenameNetwork(opts, args):
  """Rename a network.

  @param opts: the command line options selected by the user
  @type args: list
  @param args: a list of length 2, [old_name, new_name]
  @rtype: int
  @return: the desired exit code

  """
  network_name, new_name = args
  op = opcodes.OpNetworkRename(network_name=network_name, new_name=new_name)
  SubmitOrSend(op, opts)


commands = {
  "add": (
    AddNetwork, ARGS_ONE_NETWORK,
    [DRY_RUN_OPT, NETWORK_OPT, GATEWAY_OPT, ADD_RESERVED_IPS_OPT,
     MAC_PREFIX_OPT, NETWORK6_OPT, GATEWAY6_OPT, NETWORK_TYPE_OPT,
     NOCONFLICTSCHECK_OPT, TAG_ADD_OPT, PRIORITY_OPT] + SUBMIT_OPTS,
    "<network-name>", "Add a new IP network to the cluster"),
  "list": (
    ListNetworks, ARGS_MANY_NETWORKS,
    [NOHDR_OPT, SEP_OPT, FIELDS_OPT, VERBOSE_OPT],
    "[<network-name>...]",
    "Lists the IP networks in the cluster. The available fields can be shown"
    " using the \"list-fields\" command (see the man page for details)."
    " The default list is (in order): %s." % utils.CommaJoin(_LIST_DEF_FIELDS)),
  "list-fields": (
    ListNetworkFields, [ArgUnknown()], [NOHDR_OPT, SEP_OPT], "[<fields>...]",
    "Lists all available fields for networks"),
  "info": (
    ShowNetworkConfig, ARGS_MANY_NETWORKS, [FORCE_OPT],
    "[--force] [<network>...]", "Show information about the network(s)"),
  "modify": (
    SetNetworkParams, ARGS_ONE_NETWORK,
    [DRY_RUN_OPT] + SUBMIT_OPTS +
    [ADD_RESERVED_IPS_OPT,
     REMOVE_RESERVED_IPS_OPT, GATEWAY_OPT, MAC_PREFIX_OPT, NETWORK6_OPT,
     GATEWAY6_OPT, NETWORK_TYPE_OPT, PRIORITY_OPT],
    "<network>", "Alters the parameters of a network"),
  "connect": (
    ConnectNetwork,
    [ArgNetwork(min=1, max=1),
     ArgGroup()],
    [NOCONFLICTSCHECK_OPT, PRIORITY_OPT, NIC_PARAMS_OPT],
    "<network> [<group>...]",
    "Map a given network to the specified node group"
    " with given mode and link (netparams)"),
  "disconnect": (
    DisconnectNetwork,
    [ArgNetwork(min=1, max=1), ArgGroup()],
    [PRIORITY_OPT],
    "<network> [<group>...]",
    "Unmap a given network from a specified node group"),
  "remove": (
    RemoveNetwork, ARGS_ONE_NETWORK,
    [FORCE_OPT, DRY_RUN_OPT] + SUBMIT_OPTS + [PRIORITY_OPT],
    "[--dry-run] <network>",
    "Remove an (empty) network from the cluster"),
  "rename": (
    RenameNetwork, [ArgGroup(min=2, max=2)],
    [DRY_RUN_OPT] + SUBMIT_OPTS + [PRIORITY_OPT],
    "[--dry-run] <old-name> <new-name>", "Rename a network"),
  "list-tags": (
    ListTags, ARGS_ONE_NETWORK, [],
    "<network>", "List the tags of the given network"),
  "add-tags": (
    AddTags, [ArgNetwork(min=1, max=1), ArgUnknown()],
    [TAG_SRC_OPT, PRIORITY_OPT] + SUBMIT_OPTS,
    "<network> <tag>...", "Add tags to the given network"),
  "remove-tags": (
    RemoveTags, [ArgNetwork(min=1, max=1), ArgUnknown()],
    [TAG_SRC_OPT, PRIORITY_OPT] + SUBMIT_OPTS,
    "<network> <tag>...", "Remove tags from given network"),
}


def Main():
  return GenericMain(commands, override={"tag_type": constants.TAG_NETWORK})
