pub use crate::error::HashError;
use crate::error::Result;

#[cfg(feature = "sha2")]
mod sha2;
#[cfg(feature = "sha2")]
pub use sha2::Sha2;

#[cfg(feature = "sha3")]
mod sha3;
#[cfg(feature = "sha3")]
pub use sha3::Sha3;

#[cfg(feature = "shake")]
mod shake;
#[cfg(feature = "shake")]
pub use shake::Shake;

#[cfg(feature = "blake2")]
mod blake2;

#[cfg(feature = "blake3")]
mod blake3;

#[cfg(any(feature = "sha1", feature = "md5"))]
mod legacy;

pub mod prelude {
    pub use super::Hash;
    pub use super::HashAlgorithm;
    pub use super::HashError;
    pub use super::HashProvider;
    pub use super::XofAlgorithm;
}

#[derive(Debug, PartialEq, Eq, Clone)]
pub struct Hash<'d> {
    algorithm: HashAlgorithm,
    data: &'d [u8],
    hash: Vec<u8>,
}

impl<'d> Hash<'d> {
    pub fn new(algorithm: HashAlgorithm, data: &'d [u8], hash: Vec<u8>) -> Self {
        Self {
            algorithm,
            data,
            hash,
        }
    }
}

impl<'d> AsRef<[u8]> for Hash<'d> {
    fn as_ref(&self) -> &[u8] {
        &self.hash
    }
}

pub trait HashProvider {
    fn hash<'d>(
        &self,
        algorithm: HashAlgorithm,
        data: &'d [u8],
    ) -> miette::Result<Hash<'d>, HashError>;

    fn xof(
        &self,
        algorithm: XofAlgorithm,
        data: &[u8],
        output_len: usize,
    ) -> Result<Vec<u8>, HashError>;
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
#[non_exhaustive]
pub enum HashAlgorithm {
    // SHA-2
    #[cfg(feature = "sha2")]
    Sha224,
    #[cfg(feature = "sha2")]
    Sha256,
    #[cfg(feature = "sha2")]
    Sha384,
    #[cfg(feature = "sha2")]
    Sha512,
    #[cfg(feature = "sha2")]
    Sha512_224,
    #[cfg(feature = "sha2")]
    Sha512_256,

    // SHA-3
    #[cfg(feature = "sha3")]
    Sha3_224,
    #[cfg(feature = "sha3")]
    Sha3_256,
    #[cfg(feature = "sha3")]
    Sha3_384,
    #[cfg(feature = "sha3")]
    Sha3_512,

    // Extendable-output functions
    #[cfg(feature = "shake")]
    Shake128 { output_len: usize },

    #[cfg(feature = "shake")]
    Shake256 { output_len: usize },

    // BLAKE
    #[cfg(feature = "blake2")]
    Blake2b { output_len: usize },
    #[cfg(feature = "blake2")]
    Blake2s { output_len: usize },

    #[cfg(feature = "blake3")]
    Blake3,

    // Legacy verification
    #[cfg(any(feature = "sha1", feature = "md5"))]
    Sha1,
    #[cfg(any(feature = "sha1", feature = "md5"))]
    Md5,
}

impl HashAlgorithm {
    pub fn provider(&self) -> Result<Box<dyn HashProvider>> {
        match self {
            #[cfg(feature = "sha2")]
            HashAlgorithm::Sha224
            | HashAlgorithm::Sha256
            | HashAlgorithm::Sha384
            | HashAlgorithm::Sha512
            | HashAlgorithm::Sha512_224
            | HashAlgorithm::Sha512_256 => Ok(Box::new(Sha2)),
            #[cfg(feature = "sha3")]
            HashAlgorithm::Sha3_224
            | HashAlgorithm::Sha3_256
            | HashAlgorithm::Sha3_384
            | HashAlgorithm::Sha3_512 => Ok(Box::new(Sha3)),
            #[cfg(feature = "shake")]
            HashAlgorithm::Shake128 { .. } | HashAlgorithm::Shake256 { .. } => Ok(Box::new(Shake)),
            #[cfg(feature = "blake2")]
            HashAlgorithm::Blake2b { .. } => todo!(),
            #[cfg(feature = "blake2")]
            HashAlgorithm::Blake2s { .. } => todo!(),
            #[cfg(feature = "blake3")]
            HashAlgorithm::Blake3 => todo!(),
            #[cfg(feature = "legacy")]
            HashAlgorithm::Sha1 => todo!(),
            #[cfg(feature = "legacy")]
            HashAlgorithm::Md5 => todo!(),
        }
    }
}

#[derive(Debug)]
pub enum XofAlgorithm {
    #[cfg(feature = "shake")]
    Shake128,
    #[cfg(feature = "shake")]
    Shake256,
    #[cfg(feature = "blake3")]
    Blake3,
}
