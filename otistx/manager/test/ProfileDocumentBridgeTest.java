package vn.local.otistx.manager;

import java.math.BigDecimal;
import java.math.BigInteger;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.Map;
import vn.local.otistx.core.ProfileDocument;

/** Actual StrictDraftJson -> typed bridge -> shared core validator, no Android or mirror validator. */
public final class ProfileDocumentBridgeTest {
    private static int cases;
    private static void check(boolean value){if(!value)throw new AssertionError("Bridge check "+cases);cases++;}
    private static String document() {
        StringBuilder sections=new StringBuilder("{");
        for(String section:ProfileDocument.SECTIONS){if(sections.length()>1)sections.append(',');sections.append('"').append(section).append("\":{}");}
        sections.append('}');
        return "{\"schema_version\":1,\"profile_id\":\"test-profile\",\"profile_version\":1,\"name\":\"Hồ sơ 😀\",\"created_at\":\"2026-10-25T00:00:00Z\",\"updated_at\":\"2026-10-26T00:00:00Z\",\"template_id\":null,\"sections\":"+sections+",\"reference_evidence\":[]}";
    }
    private static void notAuthorized(ProfileDocumentBridge.Result result) {
        check(!result.activationAllowed && result.platformValidation.equals("NOT_RUN") && result.referenceAuthenticity.equals("NOT_VERIFIED") && result.semanticConsistency.equals("NOT_EVALUATED") && result.deviceAcceptance.equals("NOT_RUN"));
    }
    public static void main(String[] args) throws Exception {
        String valid=document();ProfileDocumentBridge.Result result=ProfileDocumentBridge.assess(valid);
        check(result.coreAssessed && result.structurallyValid && result.status.equals("STRUCTURALLY_VALID"));check(result.missingSections.isEmpty() && result.warnings.size()==ProfileDocument.SECTIONS.size()+1);notAuthorized(result);
        check(result.readable().contains(String.valueOf(ProfileDocument.SECTIONS.size())) && result.readable().contains("CHƯA XÁC THỰC") && result.readable().contains("KHÔNG CHO PHÉP"));
        check(ProfileDocumentBridge.assess(DraftCodec.document(valid)).structurallyValid);
        ProfileDocumentBridge.Result incomplete=ProfileDocumentBridge.assess("{\"sections\":{}}");check(incomplete.coreAssessed && !incomplete.structurallyValid && incomplete.missingSections.size()==ProfileDocument.SECTIONS.size());notAuthorized(incomplete);
        for(String section:ProfileDocument.SECTIONS)check(incomplete.errors.contains("Missing section: "+section));
        for(String token:new String[]{"1.0","1e0","true","\"1\"","9223372036854775808","-1","null"}) {
            ProfileDocumentBridge.Result bad=ProfileDocumentBridge.assess(valid.replace("\"profile_version\":1","\"profile_version\":"+token));
            check(bad.coreAssessed && !bad.structurallyValid);notAuthorized(bad);
        }
        for(String token:new String[]{"1.0","1e0","true","\"1\"","0"})check(!ProfileDocumentBridge.assess(valid.replace("\"schema_version\":1","\"schema_version\":"+token)).structurallyValid);
        check(ProfileDocumentBridge.assess(valid.replace("\"profile_version\":1","\"profile_version\":9223372036854775807")).structurallyValid);
        String precise=valid.replace("\"identity\":{}","\"identity\":{\"large\":9007199254740993,\"decimal\":0.1000000000000000000001,\"exp\":1e2,\"zero\":-0,\"nested\":[{\"unicode\":\"Tiếng Việt 😀\"}]}");
        Map<String,Object> typed=ProfileDocumentBridge.typedProfile(DraftCodec.profile(precise));
        check(typed.get("schema_version") instanceof BigInteger && typed.get("profile_version") instanceof BigInteger);
        @SuppressWarnings("unchecked") Map<String,Object> identity=(Map<String,Object>)((Map<?,?>)typed.get("sections")).get("identity");
        check(identity.get("large").equals(new BigInteger("9007199254740993")));check(identity.get("decimal").equals(new BigDecimal("0.1000000000000000000001")));check(identity.get("exp") instanceof BigDecimal && ((BigDecimal)identity.get("exp")).scale()==-2);
        check(ProfileDocumentBridge.assess(precise).structurallyValid);check(DraftCodec.editor(precise).equals(precise));
        ProfileDocument.Assessment direct=ProfileDocument.assess(typed);ProfileDocumentBridge.Result bridged=ProfileDocumentBridge.assess(precise);
        check(direct.status().equals(bridged.status) && direct.errors().equals(bridged.errors) && direct.warnings().equals(bridged.warnings));
        String evidence=valid.replace("\"reference_evidence\":[]","\"reference_evidence\":[{\"url\":\"https://unverified.invalid/spec\"}]");check(ProfileDocumentBridge.assess(evidence).structurallyValid);notAuthorized(ProfileDocumentBridge.assess(evidence));
        for(String malformed:new String[]{null,"", "[]", "{", "{\"x\":1,\"x\":2}","{\"nested\":{\"x\":1,\"x\":2}}","{\"x\":NaN}","{\"x\":1,}","{\"x\":\"\ud800\"}","{\"x\":1e2147483648}","{\"active\":true}"}) {
            ProfileDocumentBridge.Result bad=ProfileDocumentBridge.assess(malformed);check(!bad.structurallyValid && !bad.coreAssessed && bad.status.equals("INPUT_REJECTED"));notAuthorized(bad);
        }
        String nested="0";for(int i=0;i<65;i++)nested="["+nested+"]";check(!ProfileDocumentBridge.assess("{\"x\":"+nested+"}").coreAssessed);
        check(!ProfileDocumentBridge.assessUtf8(new byte[]{(byte)0xc3,0x28}).coreAssessed);check(!ProfileDocumentBridge.assessUtf8(new byte[DraftCodec.MAX_BYTES+1]).coreAssessed);check(ProfileDocumentBridge.assessUtf8(valid.getBytes(StandardCharsets.UTF_8)).structurallyValid);
        String excessive=valid.replace("\"identity\":{}","\"identity\":{\"x\":1e1001}");check(ProfileDocumentBridge.assess(excessive).coreAssessed && !ProfileDocumentBridge.assess(excessive).structurallyValid);
        String normalizedOverflow=valid.replace("\"identity\":{}","\"identity\":{\"x\":10e1000}");
        check(ProfileDocumentBridge.assess(normalizedOverflow).coreAssessed && !ProfileDocumentBridge.assess(normalizedOverflow).structurallyValid);
        boolean immutable=false;try {result.errors.clear();}catch(UnsupportedOperationException expected){immutable=true;}check(immutable);
        Path dir=Files.createTempDirectory(new java.io.File(args[0]).toPath(),"bridge-library-");LocalDraftLibrary library=new LocalDraftLibrary(dir.toFile());
        library.create("a","Incomplete allowed","{\"sections\":{}}");library.create("b","Portable",precise);byte[] before=Files.readAllBytes(dir.resolve("local-drafts-v1.json"));
        check(!ProfileDocumentBridge.assess(library.get("a").profileJson).structurallyValid);check(ProfileDocumentBridge.assess(library.get("b").profileJson).structurallyValid);
        check(java.util.Arrays.equals(before,Files.readAllBytes(dir.resolve("local-drafts-v1.json"))));check(library.get("b").profileJson.equals(precise));check(library.get("a").version==1);
        System.out.println("PASS production Manager bridge + shared ProfileDocument cases="+cases+"; structural only; Android/UI/platform NOT_RUN");
    }
}
