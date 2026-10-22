gnt-network(8) Ganeti | Version @GANETI_VERSION@
================================================

Name
----

gnt-network - Ganeti network administration

Synopsis
--------

**gnt-network** {command} [arguments...]

DESCRIPTION
-----------

The **gnt-network** command is used for network definition and
administration in the Ganeti system. Each instance NIC can be connected
to a network via the ``network`` NIC parameter. See **gnt-instance**\(8)
for more details.

BUGS
----

The ``hail`` iallocator hasn't been updated to take networks into
account in Ganeti 2.7. The only way to guarantee that it works correctly
is having your networks connected to all nodegroups. This will be fixed
in a future version.

COMMANDS
--------

ADD
~~~

| **add**
| [\--network=*network*]
| [\--gateway=*gateway*]
| [\--add-reserved-ips=*reserved-ips*]
| [\--network6=*network6*]
| [\--gateway6=*gateway6*]
| [\--mac-prefix=*macprefix*]
| [\--type=*type*]
| [\--submit] [\--print-jobid]
| [\--no-conflicts-check]
| {*network-name*}

Creates a new network with the given name. The network will be unused
initially. To connect it to a node group, use ``gnt-network connect``.
All options are optional.

The ``--type`` option states which layers the network describes:

``layer2+layer3`` (default)
  The network is a segment NICs are attached to (their ``network``
  parameter). It carries layer 2 information, the MAC prefix and the
  NIC parameters of its node group connections, and optionally IPv4
  and IPv6 networks. Without any network it is a pure layer 2 segment.

``layer3``
  The network only provides addresses, which NICs get as additional
  addresses (see the ``additional`` NIC parameter in
  **gnt-instance**\(8)). It can't have a MAC prefix. Connecting it to
  node groups is optional, and only restricts the node groups in which
  instances may use it.

The ``--network`` option allows you to specify the IPv4 network in a
CIDR notation. Networks of any size up to /32 are supported. The network
and broadcast addresses are reserved, except for /31 (point-to-point,
RFC 3021) and /32 networks, which have no such addresses. Without
``--network`` the network has no IPv4 address pool, and ``--gateway``
can't be used.

The ``--gateway`` option allows you to specify the default gateway for
this network. The gateway must be inside the network, except for /32
networks, which have no room for it; their gateway can be any on-link
address (e.g. ``169.254.0.1``) and isn't reserved.

The ``--network6`` and ``--gateway6`` options add an IPv6 network and
gateway. The IPv6 network has an address pool of its own, which works
the same as the IPv4 one. Its first address (the subnet-router anycast
address) is reserved, except for /127 and /128 networks. The gateway is
reserved if it is inside the network; it may also be a link-local
address. If a network has both an IPv4 and an IPv6 network, NICs using
``ip=pool`` get an IPv4 address.

The ``--add-reserved-ips`` option takes a comma-separated list of IPv4
and IPv6 addresses to reserve. An inclusive range of addresses is given
by its first and last address, separated by ``-``. Each address or range
must be inside the network of its family. Addresses inside a range that
are always reserved (see above) are skipped. Reserved addresses are
never handed out to NICs by ``ip=pool``. An address or range can be
followed by ``=``\ *kind*, the kind of the reservation, which is one of:

``extern`` (default)
  The address can't be assigned to NICs. It must not be in use by an
  instance.

``shared``
  The address can be assigned explicitly to any number of NICs, as
  their IP address or as an additional address. This is meant for
  service addresses announced by several instances (anycast/ECMP or
  failover by the routing layer), or for link-local addresses that are
  identical on every NIC. An address in use by an instance can be
  reserved as shared. Ganeti doesn't decide which instance serves a
  shared address; in bridged mode, using it on several NICs of the same
  segment leads to address conflicts.

Reserving addresses that are already reserved changes the kind of their
reservation. A range is processed as a whole; if one of its addresses
can't be reserved, none of them is. For example::

  --add-reserved-ips=192.0.2.5,192.0.2.100-192.0.2.199=shared,fe80::2=shared

The usage of the addresses of a network is not stored, it is derived
from the NICs referencing the network. Addresses become free as soon as
the NICs using them are removed or changed.

The ``--no-conflicts-check`` option can be used to skip the check for
conflicting IP addresses.

Note that a when connecting a network to a node group (see below) you
can specify also the NIC mode and link that will be used by instances on
that group to physically connect to this network. This allows the system
to work even if the parameters (eg. the VLAN number) change between
groups.

See **ganeti**\(7) for a description of ``--submit`` and other common
options.

MODIFY
~~~~~~

| **modify**
| [\--gateway=*gateway*]
| [\--add-reserved-ips=*reserved-ips*]
| [\--remove-reserved-ips=*reserved-ips*]
| [\--network6=*network6*]
| [\--gateway6=*gateway6*]
| [\--mac-prefix=*macprefix*]
| [\--type=*type*]
| [\--submit] [\--print-jobid]
| {*network*}

Modifies parameters from the network.

For ``--gateway``, ``--network6``, ``--gateway6`` and ``--mac-prefix``,
the value ``none`` removes the corresponding setting.

The type of a network can only be changed while no NIC references it
and it isn't connected to any node group. A MAC prefix has to be
removed before changing the type to ``layer3``, which can be done in the
same command (``--mac-prefix none --type layer3``).

The IPv4 network can't be modified. Create a new network if you want to
do so. The IPv6 network can be modified as long as all reserved
addresses and all addresses used by instances stay inside it, and
removed if there are no such addresses.

The ``--remove-reserved-ips`` option takes a comma-separated list of
IPv4 and IPv6 addresses and address ranges whose reservations are
released, regardless of their kind. A range doesn't have to match one
that was added before; addresses inside it that are not reserved are
skipped. Removing the middle of a reserved range splits it. A shared
reservation can't be released, nor changed to ``extern``, while more
than one NIC uses the address. All other options are documented in the
**add** command above.

See **ganeti**\(7) for a description of ``--submit`` and other common
options.

REMOVE
~~~~~~

| **remove** [\--submit] [\--print-jobid] {*network*}

Deletes the indicated network, which must be not connected to any node
group and not be used by any NIC, neither as its network nor for
additional addresses.

See **ganeti**\(7) for a description of ``--submit`` and other common options.

LIST
~~~~

| **list** [\--no-headers] [\--separator=*separator*] [-v]
| [-o *[+]field,...*] [network-name...]

Lists all existing networks in the cluster. If no group names are given,
then all groups are included. Otherwise, only the named groups will be
listed.

The ``--no-headers`` option will skip the initial header line. The
``--separator`` option takes an argument which denotes what will be used
between the output fields. Both these options are to help scripting.

The ``-v`` option activates verbose mode, which changes the display of
special field states (see **ganeti**\(7)).

The ``-o`` option takes a comma-separated list of output fields. If the
value of the option starts with the character ``+``, the new fields will
be added to the default list. This allows to quickly see the default
list plus a few other fields, instead of retyping the entire list of
fields.

The available fields and their meaning are:

@QUERY_FIELDS_NETWORK@

LIST-FIELDS
~~~~~~~~~~~

**list-fields** [field...]

List available fields for networks.

RENAME
~~~~~~

| **rename** [\--submit] [\--print-jobid] {*oldname*} {*newname*}

Renames a given network from *oldname* to *newname*.

See **ganeti**\(7) for a description of ``--submit`` and other common
options.

INFO
~~~~

| **info** [\--force] [network...]

Displays information about a given network. The usage map of an IPv4 or
IPv6 network is only shown if it has at most 65,536 addresses, unless
the ``--force`` option is given. As the map has one character per
address, printing it takes a long time for large networks; for IPv6
networks such as a /64 it won't finish and has to be interrupted.

CONNECT
~~~~~~~

| **connect**
| [\--no-conflicts-check]
| [{-N|\--nic-parameters} *nic-param*=*value*[,*nic-param*=*value*...]]
| {*network*} [*groups*...]

Connect a network to given node groups (all if not specified) with the
network parameters defined via the ``--nic-parameters`` option. Every
network interface will inherit those parameters if assigned to a network.
Unspecified parameters take their default values.

Networks of type ``layer3`` are connected without NIC parameters; the
connection only restricts the node groups in which instances may use
the network.

The ``--no-conflicts-check`` option can be used to skip the check for
conflicting IP addresses.

Passing *mode* and *link* as positional arguments along with
*network* and *groups* is deprecated and not supported any more.

DISCONNECT
~~~~~~~~~~

| **disconnect** {*network*} [*groups*...]

Disconnect a network from given node groups (all if not specified). This
is possible only if no instance is using the network.


Tags
~~~~

ADD-TAGS
^^^^^^^^

**add-tags** [\--from *file*] {*network*} {*tag*...}

Add tags to the given network. If any of the tags contains invalid
characters, the entire operation will abort.

If the ``--from`` option is given, the list of tags will be extended
with the contents of that file (each line becomes a tag). In this case,
there is not need to pass tags on the command line (if you do, both
sources will be used). A file name of ``-`` will be interpreted as
stdin.

LIST-TAGS
^^^^^^^^^

**list-tags** {*network*}

List the tags of the given network.

REMOVE-TAGS
^^^^^^^^^^^

**remove-tags** [\--from *file*] {*network*} {*tag*...}

Remove tags from the given network. If any of the tags are not existing
on the network, the entire operation will abort.

If the ``--from`` option is given, the list of tags to be removed will
be extended with the contents of that file (each line becomes a tag). In
this case, there is not need to pass tags on the command line (if you
do, tags from both sources will be removed). A file name of ``-`` will
be interpreted as stdin.

.. vim: set textwidth=72 :
.. Local Variables:
.. mode: rst
.. fill-column: 72
.. End:
