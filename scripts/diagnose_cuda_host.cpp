#define ORT_API_MANUAL_INIT
#include "ort_core_api.h"
#include <windows.h>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

int wmain(int count, wchar_t** arguments) {
    if (count != 5) return 2;
    const std::wstring directory = arguments[1];
    SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
    AddDllDirectory(directory.c_str());
    const auto library = LoadLibraryW((directory + L"\\onnxruntime.dll").c_str());
    if (!library) { std::cerr << "runtime load " << GetLastError(); return 3; }
    const auto base = reinterpret_cast<const OrtApiBase* (ORT_API_CALL*)()>(GetProcAddress(library, "OrtGetApiBase"))();
    const auto api = base->GetApi(24);
    auto check = [api](OrtStatus* status) {
        if (status) {
            const std::string message = api->GetErrorMessage(status);
            api->ReleaseStatus(status);
            throw std::runtime_error(message);
        }
    };
    try {
        OrtEnv* environment = nullptr;
        check(api->CreateEnv(ORT_LOGGING_LEVEL_WARNING, "sfx-isolated-cuda", &environment));
        check(api->DisableTelemetryEvents(environment));
        OrtSessionOptions* options = nullptr;
        check(api->CreateSessionOptions(&options));
        check(api->SetIntraOpNumThreads(options, 1));
        check(api->SetSessionGraphOptimizationLevel(options, ORT_ENABLE_ALL));
        check(api->EnableProfiling(options, (std::wstring(arguments[4]) + L"-profile").c_str()));
        OrtCUDAProviderOptionsV2* cuda = nullptr;
        check(api->CreateCUDAProviderOptions(&cuda));
        const char* keys[] = {"device_id"};
        const char* values[] = {"0"};
        check(api->UpdateCUDAProviderOptions(cuda, keys, values, 1));
        check(api->SessionOptionsAppendExecutionProvider_CUDA_V2(options, cuda));
        OrtSession* session = nullptr;
        check(api->CreateSession(environment, arguments[2], options, &session));
        OrtMemoryInfo* memory = nullptr;
        check(api->CreateCpuMemoryInfo(OrtArenaAllocator, OrtMemTypeDefault, &memory));
        std::ifstream input(arguments[3], std::ios::binary);
        std::ofstream output(arguments[4], std::ios::binary);
        std::vector<int64_t> tokens(154);
        int rows = 0;
        while (input.read(reinterpret_cast<char*>(tokens.data()), 154 * sizeof(int64_t))) {
            const int64_t shape[] = {1, 77};
            OrtValue* ids = nullptr;
            OrtValue* mask = nullptr;
            OrtValue* embedding = nullptr;
            check(api->CreateTensorWithDataAsOrtValue(memory, tokens.data(), 77 * sizeof(int64_t), shape, 2, ONNX_TENSOR_ELEMENT_DATA_TYPE_INT64, &ids));
            check(api->CreateTensorWithDataAsOrtValue(memory, tokens.data() + 77, 77 * sizeof(int64_t), shape, 2, ONNX_TENSOR_ELEMENT_DATA_TYPE_INT64, &mask));
            const char* names[] = {"input_ids", "attention_mask"};
            const OrtValue* inputs[] = {ids, mask};
            const char* result_names[] = {"text_embedding"};
            check(api->Run(session, nullptr, names, inputs, 2, result_names, 1, &embedding));
            float* data = nullptr;
            check(api->GetTensorMutableData(embedding, reinterpret_cast<void**>(&data)));
            output.write(reinterpret_cast<char*>(data), 512 * sizeof(float));
            api->ReleaseValue(embedding);
            api->ReleaseValue(mask);
            api->ReleaseValue(ids);
            std::cout << "row " << ++rows << std::endl;
        }
        api->ReleaseMemoryInfo(memory);
        api->ReleaseSession(session);
        api->ReleaseCUDAProviderOptions(cuda);
        api->ReleaseSessionOptions(options);
        api->ReleaseEnv(environment);
        std::cout << "runtime " << base->GetVersionString() << std::endl;
    } catch (const std::exception& error) {
        std::cerr << error.what() << std::endl;
        return 1;
    }
    return 0;
}
