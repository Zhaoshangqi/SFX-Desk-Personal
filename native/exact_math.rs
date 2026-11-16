#[link(name = "ucrt")]
extern "C" {
    fn exp(value: f64) -> f64;
}

#[no_mangle]
pub unsafe extern "C" fn sfx_exp_f32_f64(input: *const f32, output: *mut f64, count: usize) -> i32 {
    if input.is_null() || output.is_null() {
        return -1;
    }
    for index in 0..count {
        *output.add(index) = exp(f64::from(*input.add(index)));
    }
    0
}
