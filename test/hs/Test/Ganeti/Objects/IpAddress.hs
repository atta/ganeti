{-# LANGUAGE TemplateHaskell #-}
{-# OPTIONS_GHC -fno-warn-orphans #-}

{-| Unittests for IP addresses and networks.

-}

{-

Copyright (C) 2026 the Ganeti project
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

module Test.Ganeti.Objects.IpAddress
  ( testObjects_IpAddress
  , genIpAddress
  , genIpNetwork
  ) where

import Data.Bits (shiftL, (.|.))
import Data.Maybe (fromJust, isNothing)
import Test.QuickCheck
import qualified Test.HUnit as HUnit
import qualified Text.JSON as J

import Test.Ganeti.TestHelper
import Test.Ganeti.TestCommon

import Ganeti.Objects.IpAddress

-- * Arbitrary instances

instance Arbitrary IpVersion where
  arbitrary = elements [minBound..maxBound]

-- | Generates an address of the given version. IPv6 addresses are biased
-- towards zero groups, to cover their compression.
genIpAddress :: IpVersion -> Gen IpAddress
genIpAddress IPv4 =
  fromJust . mkIpAddress IPv4 <$> choose (0, 2 ^ (32 :: Int) - 1)
genIpAddress IPv6 = do
  groups <- vectorOf 8 $ frequency [ (3, return 0)
                                   , (1, choose (1, 15))
                                   , (2, choose (0, 65535)) ]
  return . fromJust . mkIpAddress IPv6 $
    foldl (\acc g -> acc `shiftL` 16 .|. g) 0 groups

instance Arbitrary IpAddress where
  arbitrary = arbitrary >>= genIpAddress

-- | Generates a network of the given version.
genIpNetwork :: IpVersion -> Gen IpNetwork
genIpNetwork ver = do
  addr <- genIpAddress ver
  len <- choose (0, versionBits ver)
  return . fromJust $ mkIpNetwork addr len

instance Arbitrary IpNetwork where
  arbitrary = arbitrary >>= genIpNetwork

-- * Test cases

prop_IpAddress_serialisation :: IpAddress -> Property
prop_IpAddress_serialisation = testSerialisation

prop_IpNetwork_serialisation :: IpNetwork -> Property
prop_IpNetwork_serialisation = testSerialisation

-- | Parsing the textual representation gives back the address.
prop_IpAddress_readShow :: IpAddress -> Property
prop_IpAddress_readShow addr = readIpAddress (show addr) ==? Just addr

-- | The bounds of a network are inside it and the size matches them.
prop_IpNetwork_bounds :: IpNetwork -> Property
prop_IpNetwork_bounds net =
  conjoin [ property . ipNetContains net $ ipNetFirst net
          , property . ipNetContains net $ ipNetLast net
          , ipToInteger (ipNetLast net) - ipToInteger (ipNetFirst net) + 1
            ==? ipNetSize net
          , property . not . ipNetContains net . ipAddressSucc $ ipNetLast net
          ]

-- | Known textual representations, following RFC 5952.
case_IpAddress_known :: HUnit.Assertion
case_IpAddress_known =
  mapM_ (\(input, expected) ->
          HUnit.assertEqual ("Parsing " ++ input) (Just expected)
            (show <$> (readIpAddress input :: Maybe IpAddress)))
    [ ("192.0.2.1", "192.0.2.1")
    , ("0.0.0.0", "0.0.0.0")
    , ("255.255.255.255", "255.255.255.255")
    , ("::", "::")
    , ("::1", "::1")
    , ("1::", "1::")
    , ("2001:DB8::0001", "2001:db8::1")
    , ("2001:db8:0:0:1:0:0:1", "2001:db8::1:0:0:1")
    , ("2001:0:0:1:0:0:0:1", "2001:0:0:1::1")
    , ("2001:db8:0:1:1:1:1:1", "2001:db8:0:1:1:1:1:1")
    , ("1:2:3:4:5:6:7::", "1:2:3:4:5:6:7:0")
    , ("::2:3:4:5:6:7:8", "0:2:3:4:5:6:7:8")
    , ("::ffff:192.0.2.1", "::ffff:c000:201")
    , ("64:ff9b::192.0.2.1", "64:ff9b::c000:201")
    ]

-- | Invalid addresses are rejected.
case_IpAddress_invalid :: HUnit.Assertion
case_IpAddress_invalid =
  mapM_ (\input ->
          HUnit.assertBool ("Parsing " ++ input ++ " should fail")
            (isNothing (readIpAddress input :: Maybe IpAddress)))
    [ "", "1.2.3", "1.2.3.4.5", "256.1.1.1", "01.2.3.4", "1.2.3.-4"
    , "1::2::3", ":1::", "1::2:", ":::", "1:2:3:4:5:6:7:8:9"
    , "1:2:3:4:5:6:7:8::", "12345::", "g::", "1.2.3.4::", "::1.2.3"
    ]

-- | Networks are parsed and their host bits are cleared.
case_IpNetwork_read :: HUnit.Assertion
case_IpNetwork_read = do
  let net = fromJust $ readIpNetwork "2001:db8::1/64"
  HUnit.assertEqual "network" "2001:db8::/64" (show net)
  HUnit.assertEqual "last" "2001:db8::ffff:ffff:ffff:ffff"
    (show $ ipNetLast net)
  HUnit.assertEqual "size" (2 ^ (64 :: Int)) (ipNetSize net)
  HUnit.assertBool "invalid prefix length"
    (isNothing (readIpNetwork "192.0.2.0/33" :: Maybe IpNetwork))

-- | The textual representation matches the one of Python's ipaddress
-- module. IPv4-mapped addresses are excluded, as their representation
-- differs between Python versions.
casePyCompatIpAddresses :: HUnit.Assertion
casePyCompatIpAddresses = do
  let mapped = fromJust $ readIpNetwork "::ffff:0:0/96"
  addrs <- genSample . vectorOf 500 $
             arbitrary `suchThat` (not . ipNetContains mapped)
  py_stdout <-
    runPython "import ipaddress\n\
              \import json\n\
              \import sys\n\
              \addrs = json.load(sys.stdin)\n\
              \print(json.dumps([str(ipaddress.IPv6Address(int(a[1:]))\n\
              \                      if a[0] == '6' else\n\
              \                      ipaddress.IPv4Address(int(a[1:])))\n\
              \                  for a in addrs]))\n"
      (J.encode [ (if ipVersion a == IPv6 then "6" else "4")
                  ++ show (ipToInteger a) | a <- addrs ])
    >>= checkPythonResult
  case J.decode py_stdout of
    J.Ok strs -> HUnit.assertEqual "Python representation differs"
                   strs (map show addrs)
    J.Error msg -> HUnit.assertFailure $ "Can't decode Python output: " ++ msg

testSuite "Objects_IpAddress"
  [ 'prop_IpAddress_serialisation
  , 'prop_IpNetwork_serialisation
  , 'prop_IpAddress_readShow
  , 'prop_IpNetwork_bounds
  , 'case_IpAddress_known
  , 'case_IpAddress_invalid
  , 'case_IpNetwork_read
  , 'casePyCompatIpAddresses
  ]
