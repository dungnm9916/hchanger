package vn.local.otistx.manager;

import java.nio.ByteBuffer;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Map;
import vn.local.otistx.core.ProfileDocument;

/** Strict exact-number input adapter to the shared structural validator, never a profile compiler/writer. */
public final class ProfileDocumentBridge {
    private ProfileDocumentBridge(){}
    public static final class Result {
        public final String status,contractVersion;
        public final boolean coreAssessed,structurallyValid;
        public final List<String> errors,warnings,missingSections;
        public final String platformValidation="NOT_RUN",referenceAuthenticity="NOT_VERIFIED",semanticConsistency="NOT_EVALUATED",deviceAcceptance="NOT_RUN";
        public final boolean activationAllowed=false;
        private Result(String status,boolean coreAssessed,boolean valid,List<String> errors,List<String> warnings,List<String> missing) {
            this.status=status;this.coreAssessed=coreAssessed;structurallyValid=valid;contractVersion="draft-profile-document-1";
            this.errors=Collections.unmodifiableList(new ArrayList<>(errors));this.warnings=Collections.unmodifiableList(new ArrayList<>(warnings));missingSections=Collections.unmodifiableList(new ArrayList<>(missing));
        }
        public String readable() {
            StringBuilder text=new StringBuilder("KIỂM TRA CẤU TRÚC · ").append(status).append("\nContract: ").append(contractVersion)
                .append("\nCore validator đã chạy: ").append(coreAssessed?"CÓ":"CHƯA (input bị từ chối)")
                .append("\nPlatform: CHƯA CHẠY · nguồn tham chiếu: CHƯA XÁC THỰC")
                .append("\nNgữ nghĩa: CHƯA ĐÁNH GIÁ · thiết bị: CHƯA CHẠY · kích hoạt: KHÔNG CHO PHÉP")
                .append("\nKết quả dành cho snapshot lúc bấm kiểm tra; bản nháp không được sửa/lưu tự động.");
            text.append("\nThiếu nhóm (trong ").append(ProfileDocument.SECTIONS.size()).append(" nhóm): ").append(missingSections.isEmpty()?(coreAssessed?"không thiếu":"chưa đọc được input"):String.join(", ",missingSections));
            text.append("\nLỗi: ").append(errors.size());for(String error:errors)text.append("\n• ").append(error);
            text.append("\nCảnh báo: ").append(warnings.size());for(String warning:warnings)text.append("\n• ").append(warning);
            return text.toString();
        }
    }
    public static Result assessUtf8(byte[] bytes) {
        try {
            if(bytes==null || bytes.length==0 || bytes.length>DraftCodec.MAX_BYTES)throw new IllegalArgumentException("JSON byte budget must be 1..262144");
            return assess(StandardCharsets.UTF_8.newDecoder().onMalformedInput(CodingErrorAction.REPORT).onUnmappableCharacter(CodingErrorAction.REPORT).decode(ByteBuffer.wrap(bytes)).toString());
        }catch(java.nio.charset.CharacterCodingException | IllegalArgumentException error){return rejected(error);}
    }
    public static Result assess(String raw) {
        try {
            Map<String,Object> profile=DraftCodec.profile(raw);
            Map<String,Object> typed=typedProfile(profile);
            ProfileDocument.Assessment result=ProfileDocument.assess(typed);
            List<String> missing=new ArrayList<>();Object sections=profile.get("sections");
            for(String section:ProfileDocument.SECTIONS)if(!(sections instanceof Map) || !((Map<?,?>)sections).containsKey(section))missing.add(section);
            return new Result(result.status(),true,result.structurallyValid(),result.errors(),result.warnings(),missing);
        }catch(IllegalArgumentException | ArithmeticException error){return rejected(error);}
    }
    private static Result rejected(Exception error) {
        return new Result("INPUT_REJECTED",false,false,Collections.singletonList(error.getClass().getSimpleName()+": "+error.getMessage()),Collections.<String>emptyList(),Collections.<String>emptyList());
    }
    // Package-visible only for host tests of the actual adapter. Never exposed as an activation payload.
    static Map<String,Object> typedProfile(Map<String,Object> profile) {
        return vn.local.otistx.json.ExactProfileJson.typedObject(profile);
    }
}
