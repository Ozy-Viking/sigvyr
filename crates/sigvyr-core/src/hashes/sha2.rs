use digest::Digest;

use super::prelude::*;
pub use sha2::{Sha224, Sha256, Sha384, Sha512, Sha512_224, Sha512_256};

pub struct Sha2;

impl HashProvider for Sha2 {
    fn hash<'d>(
        &self,
        algorithm: HashAlgorithm,
        data: &'d [u8],
    ) -> miette::Result<Hash<'d>, HashError> {
        match algorithm {
            HashAlgorithm::Sha224 => Ok(Hash::new(algorithm, data, Sha224::digest(data).to_vec())),
            HashAlgorithm::Sha256 => Ok(Hash::new(algorithm, data, Sha256::digest(data).to_vec())),
            HashAlgorithm::Sha384 => Ok(Hash::new(algorithm, data, Sha384::digest(data).to_vec())),
            HashAlgorithm::Sha512 => Ok(Hash::new(algorithm, data, Sha512::digest(data).to_vec())),
            HashAlgorithm::Sha512_224 => Ok(Hash::new(
                algorithm,
                data,
                Sha512_224::digest(data).to_vec(),
            )),
            HashAlgorithm::Sha512_256 => Ok(Hash::new(
                algorithm,
                data,
                Sha512_256::digest(data).to_vec(),
            )),
            #[allow(
                unreachable_patterns,
                reason = "Only SHA-2 variants exist when sha2 is the sole enabled hash feature"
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
        Err(HashError::UnsupportedXof("Sha2"))
    }
}
