use ::shake::ExtendableOutput;
pub use ::shake::{Shake128, Shake256};

use super::prelude::*;

pub struct Shake;

impl HashProvider for Shake {
    fn hash<'d>(
        &self,
        algorithm: HashAlgorithm,
        data: &'d [u8],
    ) -> miette::Result<Hash<'d>, HashError> {
        let output = match algorithm {
            HashAlgorithm::Shake128 { output_len } => {
                self.xof(XofAlgorithm::Shake128, data, output_len)?
            }
            HashAlgorithm::Shake256 { output_len } => {
                self.xof(XofAlgorithm::Shake256, data, output_len)?
            }
            #[allow(
                unreachable_patterns,
                reason = "Only SHAKE variants exist when shake is the sole enabled hash feature"
            )]
            _ => return Err(HashError::InvalidAlgorithm(algorithm)),
        };
        Ok(Hash::new(algorithm, data, output))
    }

    fn xof(
        &self,
        algorithm: XofAlgorithm,
        data: &[u8],
        output_len: usize,
    ) -> miette::Result<Vec<u8>, HashError> {
        match algorithm {
            XofAlgorithm::Shake128 => digest_xof::<Shake128>(data, output_len),
            XofAlgorithm::Shake256 => digest_xof::<Shake256>(data, output_len),
            #[cfg(feature = "blake3")]
            XofAlgorithm::Blake3 => Err(HashError::InvalidXofAlgorithm(algorithm)),
        }
    }
}

fn digest_xof<H: ExtendableOutput + Default>(
    data: &[u8],
    output_len: usize,
) -> Result<Vec<u8>, HashError> {
    let mut output = Vec::new();
    output
        .try_reserve_exact(output_len)
        .map_err(|source| HashError::XofOutputAllocation { output_len, source })?;
    output.resize(output_len, 0);
    H::digest_xof(data, &mut output);
    Ok(output)
}
