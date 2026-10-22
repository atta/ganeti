{-# LANGUAGE TemplateHaskell #-}
{-# OPTIONS_GHC -fno-warn-orphans #-}

{-| Tests for temporary configuration resources allocation

-}

{-

Copyright (C) 2014 Google Inc.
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

module Test.Ganeti.WConfd.TempRes (testWConfd_TempRes) where

import Control.Monad.State (execStateT)
import qualified Data.ByteString.UTF8 as UTF8
import qualified Data.Map as Map
import Data.Either (isLeft, isRight)
import Data.Maybe (fromJust)
import Test.QuickCheck
import qualified Test.HUnit as HUnit

import Test.Ganeti.Objects (genEmptyCluster, genValidNetwork)
import Test.Ganeti.TestCommon
import Test.Ganeti.TestHelper

import Test.Ganeti.Locking.Locks () -- the JSON ClientId instance
import Test.Ganeti.Utils.MultiMap ()

import Ganeti.Errors (GanetiException)
import Ganeti.JSON (GenericContainer(..))
import Ganeti.Objects
import Ganeti.Types (ReservationKind(..))
import Ganeti.WConfd.TempRes

-- * Instances

instance Arbitrary IPResAction where
  arbitrary = elements [minBound..maxBound]

instance Arbitrary IPReservation where
  arbitrary = IPRes <$> arbitrary <*> arbitrary <*> arbitrary

instance (Arbitrary k, Ord k, Arbitrary v, Ord v)
         => Arbitrary (TempRes k v) where
  arbitrary = mkTempRes <$> arbitrary

instance Arbitrary TempResState where
  arbitrary = TempResState <$> genMap arbitrary (genMap arbitrary arbitrary)
                           <*> arbitrary
                           <*> arbitrary
                           <*> arbitrary
                           <*> arbitrary

-- * Tests

prop_IPReservation_serialisation :: IPReservation -> Property
prop_IPReservation_serialisation = testSerialisation

prop_TempRes_serialisation :: TempRes Int Int -> Property
prop_TempRes_serialisation = testSerialisation

-- | Shared addresses can be reserved several times, also by the same job,
-- unlike external reservations.
case_reserveIp_shared :: HUnit.Assertion
case_reserveIp_shared = do
  cfg <- genSample $ genEmptyCluster 0
  net <- genSample genValidNetwork
  jobId <- genSample arbitrary
  let addr = fromJust . readIpAddress
      uuid = UTF8.fromString "net-uuid"
      net' = net { networkNetwork = Nothing
                 , networkNetwork6 = Just "2001:db8::/64"
                 , networkGateway6 = Nothing
                 , networkReservedRanges =
                     [ ReservedRange (addr "2001:db8::5") (addr "2001:db8::5")
                                     ReservationShared
                     , ReservedRange (addr "2001:db8::6") (addr "2001:db8::6")
                                     ReservationExtern ]
                 , networkUuid = uuid }
      cfg' = cfg { configNetworks = GenericContainer $ Map.singleton uuid net' }
      run addrs check =
        execStateT (mapM_ (\a -> reserveIp jobId uuid (addr a) check cfg')
                          addrs)
                   emptyTempResState :: Either GanetiException TempResState
  HUnit.assertBool "shared address reserved twice" . isRight $
    run ["2001:db8::5", "2001:db8::5"] True
  HUnit.assertBool "free address reserved twice" . isLeft $
    run ["2001:db8::7", "2001:db8::7"] True
  HUnit.assertBool "external address reserved" . isLeft $
    run ["2001:db8::6"] True
  HUnit.assertBool "external address without check" . isRight $
    run ["2001:db8::6"] False

-- * The tests combined

testSuite "WConfd/TempRes"
 [ 'prop_IPReservation_serialisation
 , 'prop_TempRes_serialisation
 , 'case_reserveIp_shared
 ]
