{-# LANGUAGE TemplateHaskell, TypeSynonymInstances, FlexibleInstances #-}
{-# OPTIONS_GHC -fno-warn-orphans #-}

module Test.Ganeti.Network
  ( testNetwork
  ) where

import qualified Data.Set as S
import Test.QuickCheck

import qualified Ganeti.Constants as C
import Ganeti.Network as Network
import Ganeti.Objects as Objects

import Test.Ganeti.Objects ()
import Test.Ganeti.TestCommon
import Test.Ganeti.TestHelper

-- * Generators

-- | Generates a network together with addresses used by NICs, taken from
-- the beginning of its prefixes.
genNetworkWithUsed :: Gen (Network, S.Set IpAddress)
genNetworkWithUsed = do
  net <- arbitrary
  used <- fmap concat . mapM genUsed $ networkPrefixes net
  return (net, S.fromList used)
  where
    genUsed prefix = do
      let size = min 512 $ ipNetSize prefix
          first = ipToInteger $ ipNetFirst prefix
      offsets <- listOf $ choose (0, size - 1)
      return [ addr | o <- offsets
                    , Just addr <- [mkIpAddress (ipNetVersion prefix)
                                                (first + o)] ]

-- | The addresses of the first prefix of a network, if it is small enough
-- to check all of them.
smallPrefixAddresses :: Network -> Maybe [IpAddress]
smallPrefixAddresses net =
  case networkPrefixes net of
    (prefix:_) | ipNetSize prefix <= 4096 -> Just $ ipNetAddresses prefix
    _ -> Nothing

-- * Test cases

-- | Free and reserved addresses add up to the size of the network.
prop_countsAddUp :: Property
prop_countsAddUp =
  forAll genNetworkWithUsed $ \(net, used) ->
    getFreeCount used net + getReservedCount used net
    ==? sum (map ipNetSize $ networkPrefixes net)

-- | Used, reserved and system reserved addresses are not free.
prop_notFree :: Property
prop_notFree =
  forAll genNetworkWithUsed $ \(net, used) ->
    let reserved = [ a | r <- networkReservedRanges net
                       , a <- [rrStart r, rrEnd r] ]
    in conjoin [ counterexample (show a) . not $ isFree used net a
               | a <- S.toList used ++ S.toList (systemReservations net)
                      ++ reserved ]

-- | 'findFree' returns the lowest free address of the first prefix.
prop_findFree :: Property
prop_findFree =
  forAll genNetworkWithUsed $ \(net, used) ->
    case smallPrefixAddresses net of
      Nothing -> property True
      Just addrs ->
        findFree used net ==? case filter (isFree used net) addrs of
                                (a:_) -> Just a
                                [] -> Nothing

-- | 'findFree' returns a free address.
prop_findFreeIsFree :: Property
prop_findFreeIsFree =
  forAll genNetworkWithUsed $ \(net, used) ->
    maybe (property True) (property . isFree used net) $ findFree used net

-- | The maps have one character per address of the prefix, marking
-- exactly the free ones, and are missing for large prefixes.
prop_getMap :: Property
prop_getMap =
  forAll genNetworkWithUsed $ \(net, used) ->
    let expected version =
          case filter ((== version) . ipNetVersion) $ networkPrefixes net of
            (p:_) | ipNetSize p <= toInteger C.networkMapMaxSize ->
              Just . map (mark used net) $ ipNetAddresses p
            _ -> Nothing
        -- keep the test fast, checking each address is slow
        small = all ((\s -> s <= 4096 || s > 65536) . ipNetSize)
                $ networkPrefixes net
    in small ==> conjoin [ getMap used net ==? expected IPv4
                         , getMap6 used net ==? expected IPv6 ]
  where mark used net a = if isFree used net a then '.' else 'X'

testSuite "Network"
  [ 'prop_countsAddUp
  , 'prop_notFree
  , 'prop_findFree
  , 'prop_findFreeIsFree
  , 'prop_getMap
  ]
