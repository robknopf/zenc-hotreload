// zc's own libtcc (vendor/tinycc): std/reload.zc's Reloader, finding this beside libtcc.h,
// asks zc for tcc's directory (`zc --tcc-dir`). Not tinycc's: zc's build puts it in tcc/.
#define ZC_OWN_LIBTCC 1
// This header's path as the C compiler found it, so zc's tcc directory, known when a
// program is compiled. The Reloader finds the zc that compiled the program from it
// (zr_default_zc). A variable, as __FILE__ in a macro would name the file that uses it.
__attribute__((unused)) static const char zc_own_tcc_header_[] = __FILE__;
#define ZC_OWN_TCC_HEADER zc_own_tcc_header_
