//! Core types and traits shared by every sigvyr backend.
//!
//! **Early development:** this release reserves the crate name and has no
//! public API yet.
pub mod error;
use error::*;

pub mod prelude {
    pub use super::error::*;
}

pub trait SigningProvider {
    fn name(&self) -> &str;

    fn list_keys(&self) -> Result<Vec<KeyInfo>, SigningError>;

    fn public_key(&self, key: &KeyId) -> Result<PublicKey, SigningError>;

    fn capabilities(&self, key: &KeyId) -> Result<KeyCapabilities, SigningError>;

    fn sign(&self, key: &KeyId, request: &SigningRequest) -> Result<Signature, SigningError>;
}

pub struct KeyId(String);

pub struct PublicKey;
pub struct PrivateKey;

pub struct SigningRequest {}
pub enum Signature {}

#[derive(Debug, PartialEq, Eq, Clone, Copy)]
pub enum SignatureAlgorithm {
    Ed25519,
    EcdsaP256Sha256,
    EcdsaP384Sha384,
    RsaPkcs1Sha256,
    RsaPkcs1Sha512,
    RsaPssSha256,
    RsaPssSha512,
    MlDsa44,
    MlDsa65,
    MlDsa87,
}

pub enum KeyManagementCapability {
    Generate,
    Import,
    ExportPublic,
    ExportPrivate,
    Delete,
    Rotate,
    Revoke,
    Rename,
    ImportCertificate,
    ExportCertificate,
    GenerateCsr,
}

pub struct KeyProtection {
    pub hardware_backed: bool,
    pub private_key_exportable: bool,
    pub requires_pin: bool,
    pub requires_touch: bool,
    pub requires_user_presence: bool,
    pub requires_user_verification: bool,
}

pub enum SigningCapability {
    Message,
    Prehashed,
}

bitflags::bitflags! {
    #[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
    pub struct KeyCapabilities: u32 {
        const SIGN        = 1 << 0;
        const VERIFY      = 1 << 1;
        const ENCRYPT     = 1 << 2;
        const DECRYPT     = 1 << 3;
        const KEY_AGREE   = 1 << 4;
        const ENCAPSULATE = 1 << 5;
        const DECAPSULATE = 1 << 6;
        const DERIVE      = 1 << 7;
        const WRAP        = 1 << 8;
        const UNWRAP      = 1 << 9;
        const ATTEST      = 1 << 10;
    }
}

pub enum KeyClass {
    Public,
    Private,
    KeyPair,
    Secret,
}

pub struct KeyInfo {
    pub id: KeyId,
    pub label: Option<String>,
    pub key_type: KeyType,
    pub class: KeyClass,
    pub capabilities: KeyCapabilities,
    pub protection: KeyProtection,
    pub signature_algorithms: Vec<SignatureAlgorithm>,
}

#[derive(Debug, Clone, PartialEq, Eq, Hash)]
#[non_exhaustive]
pub enum KeyType {
    // Classical asymmetric
    Rsa { bits: u32 },
    Ec(EcCurve),
    Ed25519,
    Ed448,
    X25519,
    X448,

    // Post-quantum asymmetric
    MlDsa(MlDsaVariant),
    SlhDsa(SlhDsaVariant),
    MlKem(MlKemVariant),
    FnDsa(FnDsaVariant),

    // Symmetric
    Aes(AesVariant),
    ChaCha20,
    Hmac(HashAlgorithm),
}
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
#[non_exhaustive]
pub enum EcCurve {
    Secp256r1,
    Secp384r1,
    Secp521r1,
    Secp256k1,
    BrainpoolP256r1,
    BrainpoolP384r1,
    BrainpoolP512r1,
}
pub enum MlDsaVariant {
    MlDsa44,
    MlDsa65,
    MlDsa87,
}

pub enum MlKemVariant {
    MlKem512,
    MlKem768,
    MlKem1024,
}

pub enum FnDsaVariant {
    FnDsa512,
    FnDsa1024,
}

pub enum SlhDsaVariant {
    Sha2_128s,
    Sha2_128f,
    Sha2_192s,
    Sha2_192f,
    Sha2_256s,
    Sha2_256f,
    Shake128s,
    Shake128f,
    Shake192s,
    Shake192f,
    Shake256s,
    Shake256f,
}

pub enum AesVariant {
    Aes128,
    Aes192,
    Aes256,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
#[non_exhaustive]
pub enum HashAlgorithm {
    // SHA-2
    Sha224,
    Sha256,
    Sha384,
    Sha512,
    Sha512_224,
    Sha512_256,

    // SHA-3
    Sha3_224,
    Sha3_256,
    Sha3_384,
    Sha3_512,

    // Extendable-output functions
    Shake128 { output_len: usize },
    Shake256 { output_len: usize },

    // BLAKE
    Blake2b { output_len: usize },
    Blake2s { output_len: usize },
    Blake3,

    // Legacy verification
    Sha1,
    Md5,
}

pub enum XofAlgorithm {
    Shake128,
    Shake256,
    Blake3,
}
pub trait HashProvider {
    fn hash(&self, algorithm: HashAlgorithm, data: &[u8]) -> Result<Vec<u8>, HashError>;

    fn xof(
        &self,
        algorithm: XofAlgorithm,
        data: &[u8],
        output_len: usize,
    ) -> Result<Vec<u8>, HashError>;
}
