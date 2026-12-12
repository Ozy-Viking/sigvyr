use digest::Digest;

use super::prelude::*;
pub use sha3::{Sha3_224, Sha3_256, Sha3_384, Sha3_512};

pub struct Sha3;

impl HashProvider for Sha3 {
    fn hash<'d>(
        &self,
        algorithm: HashAlgorithm,
        data: &'d [u8],
    ) -> miette::Result<Hash<'d>, HashError> {
        match algorithm {
            HashAlgorithm::Sha3_224 => {
                Ok(Hash::new(algorithm, data, Sha3_224::digest(data).to_vec()))
            }
            HashAlgorithm::Sha3_256 => {
                Ok(Hash::new(algorithm, data, Sha3_256::digest(data).to_vec()))
            }
            HashAlgorithm::Sha3_384 => {
                Ok(Hash::new(algorithm, data, Sha3_384::digest(data).to_vec()))
            }
            HashAlgorithm::Sha3_512 => {
                Ok(Hash::new(algorithm, data, Sha3_512::digest(data).to_vec()))
            }
            #[allow(
                unreachable_patterns,
                reason = "Only SHA-3 variants exist when sha3 is the sole enabled hash feature"
            )]
            _ => return Err(HashError::InvalidAlgorithm(algorithm)),
        }
    }

    fn xof(
        &self,
        _algorithm: XofAlgorithm,
        _data: &[u8],
        _output_len: usize,
    ) -> miette::Result<Vec<u8>, HashError> {
        Err(HashError::UnsupportedXof("Sha3"))
    }
}
