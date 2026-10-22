{-| IPv4 and IPv6 addresses and networks

Addresses are represented by their version and their numeric value, so
that both versions can be handled by the same arithmetic. The textual
representation matches the one of Python's @ipaddress@ module (RFC 5952
for IPv6).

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

module Ganeti.Objects.IpAddress
  ( IpVersion(..)
  , versionBits
  , IpAddress
  , ipVersion
  , ipToInteger
  , mkIpAddress
  , readIpAddress
  , ipAddressSucc
  , IpNetwork
  , ipNetVersion
  , ipNetPrefixLen
  , mkIpNetwork
  , readIpNetwork
  , ipNetFirst
  , ipNetLast
  , ipNetSize
  , ipNetContains
  , ipNetAddresses
  , ipNetSystemReservations
  ) where

import Control.Monad (unless, when)
import Control.Monad.Fail (MonadFail)
import Data.Bits (shiftL, shiftR, (.&.), (.|.), complement)
import Data.Char (isDigit, isHexDigit, toLower)
import Data.List (intercalate, isInfixOf)
import Numeric (readHex, showHex)
import Text.JSON (JSON(..), JSValue(..), fromJSString)

import Ganeti.Utils (sepSplit)

-- * Versions

-- | The version of an address or network.
data IpVersion = IPv4 | IPv6
  deriving (Eq, Ord, Show, Enum, Bounded)

-- | The number of bits of the addresses of a version.
versionBits :: IpVersion -> Int
versionBits IPv4 = 32
versionBits IPv6 = 128

-- * Addresses

-- | An IPv4 or IPv6 address.
data IpAddress = IpAddress { ipVersion :: IpVersion
                           , ipToInteger :: Integer
                           }
  deriving (Eq, Ord)

-- | Creates an address from its numeric value.
mkIpAddress :: (MonadFail m) => IpVersion -> Integer -> m IpAddress
mkIpAddress fam n = do
  when (n < 0 || n >= 2 ^ versionBits fam) . fail $
    "Value " ++ show n ++ " out of range for an " ++ show fam ++ " address"
  return $ IpAddress fam n

-- | The next address, without checking for an overflow.
ipAddressSucc :: IpAddress -> IpAddress
ipAddressSucc (IpAddress fam n) = IpAddress fam (n + 1)

instance Show IpAddress where
  show (IpAddress IPv4 n) = showIp4 n
  show (IpAddress IPv6 n) = showIp6 n

instance JSON IpAddress where
  showJSON = showJSON . show
  readJSON (JSString s) = readIpAddress (fromJSString s)
  readJSON v = fail $ "Invalid JSON value " ++ show v ++ " for an IP address"

-- | Parses an IPv4 or IPv6 address. The version is chosen by the
-- presence of a colon.
readIpAddress :: (MonadFail m) => String -> m IpAddress
readIpAddress s
  | ':' `elem` s = IpAddress IPv6 <$> readIp6 s
  | otherwise = IpAddress IPv4 <$> readIp4 s

-- | Combines a list of numbers of the given bit width into one number.
fromParts :: Int -> [Integer] -> Integer
fromParts bits = foldl (\acc x -> acc `shiftL` bits .|. x) 0

-- | Splits a number into a given count of parts of the given bit width.
toParts :: Int -> Int -> Integer -> [Integer]
toParts bits count n =
  [ (n `shiftR` (bits * i)) .&. (2 ^ bits - 1)
  | i <- [count - 1, count - 2 .. 0] ]

showIp4 :: Integer -> String
showIp4 = intercalate "." . map show . toParts 8 4

readIp4 :: (MonadFail m) => String -> m Integer
readIp4 s =
  case sepSplit '.' s of
    parts@[_, _, _, _] -> fromParts 8 <$> mapM octet parts
    _ -> failParse
  where
    failParse = fail $ "Can't parse IPv4 address from string " ++ s
    octet o = do
      unless (not (null o) && length o <= 3 && all isDigit o) failParse
      -- leading zeros are rejected, as by Python's ipaddress module
      when (length o > 1 && head o == '0') failParse
      let v = read o
      when (v > 255) failParse
      return v

-- | Formats an IPv6 address as recommended by RFC 5952: lower case,
-- without leading zeros, and with the longest run of at least two zero
-- groups (the first one if there are several) replaced by @::@.
showIp6 :: Integer -> String
showIp6 n =
  let groups = toParts 16 8 n
      runs = [ (len, start)
             | start <- [0 .. 7]
             , start == 0 || groups !! (start - 1) /= 0
             , let len = length . takeWhile (== 0) $ drop start groups
             , len >= 2 ]
      hex = intercalate ":" . map (`showHex` "")
  in case runs of
       [] -> hex groups
       _ -> let (len, start) = foldl1 longer runs
                longer a@(la, _) b@(lb, _) = if lb > la then b else a
            in hex (take start groups) ++ "::"
               ++ hex (drop (start + len) groups)

readIp6 :: (MonadFail m) => String -> m Integer
readIp6 s = do
  groups <- case splitDoubleColon "" s of
    Just (front, back) -> do
      fs <- parseGroups False front
      bs <- parseGroups True back
      let missing = 8 - length fs - length bs
      when (missing < 1) failParse
      return $ fs ++ replicate missing 0 ++ bs
    Nothing -> do
      gs <- parseGroups True s
      when (length gs /= 8) failParse
      return gs
  return $ fromParts 16 groups
  where
    failParse = fail $ "Can't parse IPv6 address from string " ++ s
    splitDoubleColon acc (':':':':rest) = Just (reverse acc, rest)
    splitDoubleColon acc (c:rest) = splitDoubleColon (c:acc) rest
    splitDoubleColon _ [] = Nothing
    -- an embedded IPv4 address may replace the last two groups
    parseGroups _ "" = return []
    parseGroups allowIp4 str = do
      when ("::" `isInfixOf` str) failParse
      let parts = sepSplit ':' str
      case reverse parts of
        (lastPart:rest) | '.' `elem` lastPart -> do
          unless allowIp4 failParse
          v4 <- readIp4 lastPart
          front <- mapM hexGroup (reverse rest)
          return $ front ++ toParts 16 2 v4
        _ -> mapM hexGroup parts
    hexGroup g = do
      unless (not (null g) && length g <= 4 && all isHexDigit g) failParse
      case readHex (map toLower g) of
        [(v, "")] -> return v
        _ -> failParse

-- * Networks

-- | An IPv4 or IPv6 network, given by its first address and its prefix
-- length.
data IpNetwork = IpNetwork { ipNetFirst :: IpAddress
                           , ipNetPrefixLen :: Int
                           }
  deriving (Eq, Ord)

-- | The version of a network.
ipNetVersion :: IpNetwork -> IpVersion
ipNetVersion = ipVersion . ipNetFirst

-- | Creates a network from an address and a prefix length. Host bits of
-- the address are cleared.
mkIpNetwork :: (MonadFail m) => IpAddress -> Int -> m IpNetwork
mkIpNetwork (IpAddress fam n) len = do
  let bits = versionBits fam
  when (len < 0 || len > bits) . fail $
    "Invalid prefix length " ++ show len ++ " for an " ++ show fam
    ++ " network"
  let hostMask = 2 ^ (bits - len) - 1
  return $ IpNetwork (IpAddress fam (n .&. complement hostMask)) len

instance Show IpNetwork where
  show (IpNetwork addr len) = show addr ++ "/" ++ show len

instance JSON IpNetwork where
  showJSON = showJSON . show
  readJSON (JSString s) = readIpNetwork (fromJSString s)
  readJSON v = fail $ "Invalid JSON value " ++ show v ++ " for an IP network"

-- | Parses a network in CIDR notation.
readIpNetwork :: (MonadFail m) => String -> m IpNetwork
readIpNetwork s =
  case sepSplit '/' s of
    [addr, len] | not (null len) && all isDigit len && length len <= 3 -> do
      addr' <- readIpAddress addr
      mkIpNetwork addr' (read len)
    _ -> fail $ "Can't parse IP network from string " ++ s

-- | The number of addresses of a network.
ipNetSize :: IpNetwork -> Integer
ipNetSize (IpNetwork addr len) = 2 ^ (versionBits (ipVersion addr) - len)

-- | The last address of a network.
ipNetLast :: IpNetwork -> IpAddress
ipNetLast net@(IpNetwork (IpAddress fam n) _) =
  IpAddress fam (n + ipNetSize net - 1)

-- | Checks whether an address is inside a network.
ipNetContains :: IpNetwork -> IpAddress -> Bool
ipNetContains net addr =
  ipVersion addr == ipNetVersion net
  && addr >= ipNetFirst net && addr <= ipNetLast net

-- | All addresses of a network, in ascending order.
ipNetAddresses :: IpNetwork -> [IpAddress]
ipNetAddresses net =
  takeWhile (<= ipNetLast net) $ iterate ipAddressSucc (ipNetFirst net)

-- | The addresses of a network that are implicitly reserved: the network
-- and broadcast addresses for IPv4 and the subnet-router anycast address
-- for IPv6. Point-to-point (\/31, \/127) and single address (\/32, \/128)
-- networks have no such addresses.
ipNetSystemReservations :: IpNetwork -> [IpAddress]
ipNetSystemReservations net
  | ipNetVersion net == IPv4 && ipNetPrefixLen net <= 30 =
      [ipNetFirst net, ipNetLast net]
  | ipNetVersion net == IPv6 && ipNetPrefixLen net <= 126 = [ipNetFirst net]
  | otherwise = []
