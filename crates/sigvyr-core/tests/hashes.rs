//! Provider tests with known answers from Python's hashlib.

#![cfg(any(feature = "sha2", feature = "sha3", feature = "shake"))]

use sigvyr_core::hashes::HashAlgorithm;

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|byte| format!("{byte:02x}")).collect()
}

fn assert_hash(algorithm: HashAlgorithm, input: &[u8], expected: &str) {
    let provider = algorithm.provider().expect("select hash provider");
    let hash = provider.hash(algorithm, input).expect("compute hash");
    assert_eq!(hex(hash.as_ref()), expected, "{algorithm:?}");
}

#[cfg(feature = "sha2")]
mod sha2 {
    use rstest::rstest;

    use super::{HashAlgorithm, assert_hash};

    #[rstest]
    #[case::sha224(
        HashAlgorithm::Sha224,
        b"abc",
        "23097d223405d8228642a477bda255b32aadbce4bda0b3f7e36c9da7"
    )]
    #[case::sha256(
        HashAlgorithm::Sha256,
        b"abc",
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )]
    #[case::sha384(HashAlgorithm::Sha384, b"abc", concat!(
        "cb00753f45a35e8bb5a03d699ac65007272c32ab0eded1631a",
        "8b605a43ff5bed8086072ba1e7cc2358baeca134c825a7",
    ))]
    #[case::sha512(HashAlgorithm::Sha512, b"abc", concat!(
        "ddaf35a193617abacc417349ae20413112e6fa4e89a97ea20a9eeee64b55d39a",
        "2192992a274fc1a836ba3c23a3feebbd454d4423643ce80e2a9ac94fa54ca49f",
    ))]
    #[case::sha512_224(
        HashAlgorithm::Sha512_224,
        b"abc",
        "4634270f707b6a54daae7530460842e20e37ed265ceee9a43e8924aa"
    )]
    #[case::sha512_256(
        HashAlgorithm::Sha512_256,
        b"abc",
        "53048e2681941ef99b2e29b76b4c7dabe4c2d0c634fc6d46e0e2f13107e7af23"
    )]
    #[case::empty_input(
        HashAlgorithm::Sha256,
        b"",
        "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    )]
    fn known_answers(
        #[case] algorithm: HashAlgorithm,
        #[case] input: &[u8],
        #[case] expected: &str,
    ) {
        assert_hash(algorithm, input, expected);
    }

    #[cfg(feature = "sha3")]
    #[test]
    fn rejects_sha3_algorithm() {
        use sigvyr_core::hashes::{HashError, HashProvider, Sha2};

        assert!(matches!(
            Sha2.hash(HashAlgorithm::Sha3_256, b"abc"),
            Err(HashError::InvalidAlgorithm(HashAlgorithm::Sha3_256))
        ));
    }

    #[cfg(feature = "shake")]
    #[test]
    fn rejects_xof_requests() {
        use sigvyr_core::hashes::{HashError, HashProvider, Sha2, XofAlgorithm};

        assert!(matches!(
            Sha2.xof(XofAlgorithm::Shake128, b"abc", 16),
            Err(HashError::UnsupportedXof("Sha2"))
        ));
    }
}

#[cfg(feature = "sha3")]
mod sha3 {
    use rstest::rstest;

    use super::{HashAlgorithm, assert_hash};

    #[rstest]
    #[case::sha3_224(
        HashAlgorithm::Sha3_224,
        b"abc",
        "e642824c3f8cf24ad09234ee7d3c766fc9a3a5168d0c94ad73b46fdf"
    )]
    #[case::sha3_256(
        HashAlgorithm::Sha3_256,
        b"abc",
        "3a985da74fe225b2045c172d6bd390bd855f086e3e9d525b46bfe24511431532"
    )]
    #[case::sha3_384(HashAlgorithm::Sha3_384, b"abc", concat!(
        "ec01498288516fc926459f58e2c6ad8df9b473cb0fc08c259",
        "6da7cf0e49be4b298d88cea927ac7f539f1edf228376d25",
    ))]
    #[case::sha3_512(HashAlgorithm::Sha3_512, b"abc", concat!(
        "b751850b1a57168a5693cd924b6b096e08f621827444f70d884f5d0240d2712e10",
        "e116e9192af3c91a7ec57647e3934057340b4cf408d5a56592f8274eec53f0",
    ))]
    #[case::empty_input(
        HashAlgorithm::Sha3_256,
        b"",
        "a7ffc6f8bf1ed76651c14756a061d662f580ff4de43b49fa82d80a4b80f8434a"
    )]
    fn known_answers(
        #[case] algorithm: HashAlgorithm,
        #[case] input: &[u8],
        #[case] expected: &str,
    ) {
        assert_hash(algorithm, input, expected);
    }

    #[cfg(feature = "sha2")]
    #[test]
    fn rejects_sha2_algorithm() {
        use sigvyr_core::hashes::{HashError, HashProvider, Sha3};

        assert!(matches!(
            Sha3.hash(HashAlgorithm::Sha256, b"abc"),
            Err(HashError::InvalidAlgorithm(HashAlgorithm::Sha256))
        ));
    }

    #[cfg(feature = "shake")]
    #[test]
    fn rejects_xof_requests() {
        use sigvyr_core::hashes::{HashError, HashProvider, Sha3, XofAlgorithm};

        assert!(matches!(
            Sha3.xof(XofAlgorithm::Shake128, b"abc", 16),
            Err(HashError::UnsupportedXof("Sha3"))
        ));
    }
}

#[cfg(feature = "shake")]
mod shake {
    use rstest::rstest;
    use sigvyr_core::hashes::{HashError, HashProvider, Shake, XofAlgorithm};

    use super::{HashAlgorithm, assert_hash, hex};

    #[rstest]
    #[case::shake128(|output_len| HashAlgorithm::Shake128 { output_len }, XofAlgorithm::Shake128, concat!(
        "5881092dd818bf5cf8a3ddb793fbcba74097d5c526a6d35f97b83351940f2cc84",
        "4c50af32acd3f2cdd066568706f509bc1bdde58295dae3f891a9a0fca578378",
    ))]
    #[case::shake256(|output_len| HashAlgorithm::Shake256 { output_len }, XofAlgorithm::Shake256, concat!(
        "483366601360a8771c6863080cc4114d8db44530f8f1e1ee4f94ea37e78b5739",
        "d5a15bef186a5386c75744c0527e1faa9f8726e462a12a4feb06bd8801e751e4",
    ))]
    fn known_answers(
        #[case] algorithm: fn(usize) -> HashAlgorithm,
        #[case] xof: XofAlgorithm,
        #[case] expected: &str,
        #[values(0, 16, 64)] output_len: usize,
    ) {
        let expected = &expected[..output_len * 2];
        assert_hash(algorithm(output_len), b"abc", expected);

        let output = Shake.xof(xof, b"abc", output_len).expect("compute XOF");
        assert_eq!(hex(&output), expected);
    }

    #[test]
    fn rejects_output_length_that_overflows_capacity() {
        assert!(matches!(
            Shake.xof(XofAlgorithm::Shake128, b"abc", usize::MAX),
            Err(HashError::XofOutputAllocation {
                output_len: usize::MAX,
                ..
            })
        ));
    }

    #[cfg(feature = "sha3")]
    #[test]
    fn rejects_sha3_algorithm() {
        assert!(matches!(
            Shake.hash(HashAlgorithm::Sha3_256, b"abc"),
            Err(HashError::InvalidAlgorithm(HashAlgorithm::Sha3_256))
        ));
    }

    #[cfg(feature = "blake3")]
    #[test]
    fn rejects_blake3_xof() {
        assert!(matches!(
            Shake.xof(XofAlgorithm::Blake3, b"abc", 16),
            Err(HashError::InvalidXofAlgorithm(XofAlgorithm::Blake3))
        ));
    }
}
