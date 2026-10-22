{-| Implementation of the Ganeti network objects.

Networks don't store which of their addresses are in use. The usage is
derived from the NICs referencing a network, its reserved ranges and the
addresses that are implicitly reserved (see 'systemReservations').

-}

{-

Copyright (C) 2011, 2012, 2013 Google Inc.
All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are
met:

1. Redistributions of source code must retain the above copyright notice,
this list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright
notice, this list of conditions and the following disclaimer in the
documentation and/or other materials provided with the distribution.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS
IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED
TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR
PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR
CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL,
EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO,
PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR
PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF
LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING
NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

-}

module Ganeti.Network
  ( networkPrefixes
  , inNetwork
  , systemReservations
  , reservationKind
  , usedAddresses
  , isFree
  , findFree
  , getFreeCount
  , getReservedCount
  , getMap
  , getMap6
  ) where

import Data.List (sortOn)
import Data.Maybe (catMaybes, isJust, listToMaybe)
import qualified Data.Map as Map
import qualified Data.Set as S

import qualified Ganeti.Constants as C
import Ganeti.JSON (fromContainer)
import Ganeti.Objects
import Ganeti.Types (ReservationKind)

-- * Prefixes

-- | The IPv4 prefix of a network.
ipv4Prefix :: Network -> Maybe IpNetwork
ipv4Prefix net = do
  n <- networkNetwork net
  addr <- mkIpAddress IPv4 . ip4AddressToNumber $ ip4netAddr n
  mkIpNetwork addr (fromIntegral $ ip4netMask n)

-- | The IPv6 prefix of a network.
ipv6Prefix :: Network -> Maybe IpNetwork
ipv6Prefix net = networkNetwork6 net >>= readIpNetwork

-- | The prefixes of a network, IPv4 first.
networkPrefixes :: Network -> [IpNetwork]
networkPrefixes net = catMaybes [ipv4Prefix net, ipv6Prefix net]

-- | Checks whether an address is inside one of the prefixes of a network.
inNetwork :: Network -> IpAddress -> Bool
inNetwork net addr = any (`ipNetContains` addr) $ networkPrefixes net

-- * Reservations

-- | The addresses of a network that are implicitly reserved: the system
-- reservations of its prefixes and its gateways, if they are inside
-- them.
systemReservations :: Network -> S.Set IpAddress
systemReservations net =
  let gateways = catMaybes
        [ networkGateway net >>= mkIpAddress IPv4 . ip4AddressToNumber
        , networkGateway6 net >>= readIpAddress ]
  in S.fromList $ concatMap ipNetSystemReservations (networkPrefixes net)
                  ++ filter (inNetwork net) gateways

-- | The kind of the reserved range an address is in, if any.
reservationKind :: Network -> IpAddress -> Maybe ReservationKind
reservationKind net addr =
  listToMaybe [ rrKind r | r <- networkReservedRanges net
                         , rrStart r <= addr && addr <= rrEnd r ]

-- | The addresses of a network used by NICs, as their primary address or
-- as an additional one.
usedAddresses :: ConfigData -> String -> S.Set IpAddress
usedAddresses cfg netUuid =
  S.fromList
    [ addr | inst <- Map.elems . fromContainer $ configInstances cfg
           , nic <- instNics inst
           , (net, ip) <- (nicNetwork nic, nicIp nic)
                          : [ (Just $ nicAdditionalNetwork a, Just ip')
                            | a <- nicAdditional nic
                            , let ip' = nicAdditionalIp a ]
           , net == Just netUuid
           , Just addr <- [ip >>= readIpAddress] ]

-- | Checks whether an address is free, given the set of used addresses.
isFree :: S.Set IpAddress -> Network -> IpAddress -> Bool
isFree used net addr =
  inNetwork net addr
  && not (addr `S.member` systemReservations net)
  && not (isJust $ reservationKind net addr)
  && not (addr `S.member` used)

-- | Returns the lowest free address of the network, taken from its IPv4
-- prefix, or its IPv6 prefix if it has no IPv4 one.
--
-- Reserved ranges are skipped as a whole, so this is linear in the number
-- of used addresses and ranges, not in the size of the prefix.
findFree :: S.Set IpAddress -> Network -> Maybe IpAddress
findFree used net = do
  prefix <- listToMaybe $ networkPrefixes net
  let sysres = systemReservations net
      ranges = sortOn rrStart
               . filter ((== ipNetVersion prefix) . ipVersion . rrStart)
               $ networkReservedRanges net
      lastAddr = ipNetLast prefix
      go a rs
        | a > lastAddr = Nothing
        | (r:rs') <- rs, rrEnd r < a = go a rs'
        | (r:_) <- rs, rrStart r <= a = go (ipAddressSucc $ rrEnd r) rs
        | a `S.member` sysres || a `S.member` used = go (ipAddressSucc a) rs
        | otherwise = Just a
  go (ipNetFirst prefix) ranges

-- * Statistics

-- | The number of addresses of a prefix of a network that aren't free.
nonFreeCount :: S.Set IpAddress -> Network -> IpNetwork -> Integer
nonFreeCount used net prefix =
  let lo = ipNetFirst prefix
      hi = ipNetLast prefix
      inRanges = sum [ ipToInteger (min hi $ rrEnd r)
                       - ipToInteger (max lo $ rrStart r) + 1
                     | r <- networkReservedRanges net
                     , ipVersion (rrStart r) == ipNetVersion prefix
                     , rrStart r <= hi && rrEnd r >= lo ]
      single a = ipNetContains prefix a && not (isJust $ reservationKind net a)
      singles = S.filter single $ systemReservations net `S.union` used
  in inRanges + toInteger (S.size singles)

-- | The number of free addresses of a network.
getFreeCount :: S.Set IpAddress -> Network -> Integer
getFreeCount used net =
  sum [ ipNetSize p - nonFreeCount used net p | p <- networkPrefixes net ]

-- | The number of addresses of a network that aren't free.
getReservedCount :: S.Set IpAddress -> Network -> Integer
getReservedCount used net =
  sum . map (nonFreeCount used net) $ networkPrefixes net

-- | A textual representation of the occupation of a prefix, with one
-- character per address. It is only computed for prefixes of at most
-- 'C.networkMapMaxSize' addresses.
prefixMap :: S.Set IpAddress -> Network -> IpNetwork -> Maybe String
prefixMap used net prefix
  | ipNetSize prefix > toInteger C.networkMapMaxSize = Nothing
  | otherwise = Just . go (ipToInteger $ ipNetFirst prefix) $ sortOn fst taken
  where
    lastAddr = ipToInteger $ ipNetLast prefix
    sameVersion = (== ipNetVersion prefix) . ipVersion
    taken = [ (ipToInteger $ rrStart r, ipToInteger $ rrEnd r)
            | r <- networkReservedRanges net, sameVersion $ rrStart r ]
            ++ [ (ipToInteger a, ipToInteger a)
               | a <- S.toList $ systemReservations net `S.union` used
               , sameVersion a ]
    chars c n = replicate (fromInteger n) c
    -- the addresses starting at cur, given the taken ranges in order
    go cur [] = chars '.' (lastAddr - cur + 1)
    go cur ((start, end):rest)
      | cur > lastAddr = ""
      | end < cur = go cur rest
      | start > lastAddr = go cur []
      | otherwise =
          let start' = max cur start
              end' = min lastAddr end
          in chars '.' (start' - cur) ++ chars 'X' (end' - start' + 1)
             ++ go (end' + 1) rest

-- | The usage map of the IPv4 prefix of a network, see 'prefixMap'.
getMap :: S.Set IpAddress -> Network -> Maybe String
getMap used net = ipv4Prefix net >>= prefixMap used net

-- | The usage map of the IPv6 prefix of a network, see 'prefixMap'.
getMap6 :: S.Set IpAddress -> Network -> Maybe String
getMap6 used net = ipv6Prefix net >>= prefixMap used net
