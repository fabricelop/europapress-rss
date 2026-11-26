import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

@main struct NativeClientTests {
 @MainActor static func main() async throws {
    let formatter = ISO8601DateFormatter()
    formatter.formatOptions=[.withInternetDateTime,.withFractionalSeconds]
    let now=formatter.string(from:Date())
    let entry=formatter.string(from:Date().addingTimeInterval(-300))
    let sha=String(repeating:"a",count:40)
    let tid="trv2-"+String(format:"%024x",1),nid="ttn2-"+String(format:"%024x",1)
    let rows:[[String:Any]]=(1...30).map{["trend_id":"trv2-"+String(format:"%024x",$0),"revision":1,"rank":$0,"entered_top30_at":entry,"name":"Test \($0)","status":"explicada"]}
    var calls=[String](),sent=[String:[String:Any]](),lastPU:String?,statusOverride:Int?
    var saved: String?, refreshes=0
    let store=V2SupabaseNativeClient.SessionStore(load:{saved},save:{saved=$0;return true},remove:{saved=nil})
    let c=V2SupabaseNativeClient(transport:{req in
        precondition(req.url?.host=="gafyvotjwnzwspacnfap.supabase.co")
        precondition(req.httpMethod=="POST" && req.value(forHTTPHeaderField:"Cookie")==nil)
        let path=req.url!.path
        let b=try JSONSerialization.jsonObject(with:req.httpBody!) as! [String:Any]
        var j:[String:Any];var status=200
        if path=="/auth/v1/token" {
            precondition(req.value(forHTTPHeaderField:"Authorization")==nil)
            if req.url?.query=="grant_type=refresh_token" {precondition(b["refresh_token"] as? String==saved);refreshes+=1}
            j=["access_token":"example.test.token","refresh_token":"refresh-\(refreshes)","expires_in":3600]
        } else if path=="/auth/v1/logout" {j=[:];status=204}
        else {
            precondition(req.value(forHTTPHeaderField:"Authorization")=="Bearer example.test.token")
            let op=b["op"] as! String
            calls.append(op)
            if op=="news_image" {
                precondition(path=="/functions/v1/ttactualidad-lab-preview" && b["event_id"] as? String==nid && b["verified_at"] as? String==now)
                return (Data(repeating:1,count:100_000),HTTPURLResponse(url:req.url!,statusCode:200,httpVersion:"HTTP/1.1",headerFields:["Content-Type":"image/png","ETag":"\""+String(repeating:"a",count:64)+"\""])!)
            }
            if op=="image" {
                precondition(path=="/functions/v1/ttactualidad-lab-preview" && b["trend_id"] as? String==tid && b["revision"] as? Int==1)
                return (Data(repeating:1,count:100_000),HTTPURLResponse(url:req.url!,statusCode:200,httpVersion:"HTTP/1.1",headerFields:["Content-Type":"image/png","ETag":"\""+String(repeating:"a",count:64)+"\""])!)
            }
            switch op {
            case "native_ranking":j=["project":"ttactualidad-v2","country":"ES","count":30,"captured_at":now,"snapshot_sha":sha,"mode":"lab_persistent","effects_enabled":false,"items":rows]
            case "native_marks_partial":j=["ok":true,"mode":"lab_persistent","effects_enabled":false,"complete":false,"unknown_count":29,"known_entries":[tid:entry],"marks":[:],"captured_at":now]
            case "native_news_images":j=["project":"ttittulares-v2","kind":"master_news","items":[],"total":0,"page":1,"pages":1]
            case "native_publications":
                let events:[[String:Any]]=b["news"] as? Bool==true ? []:lastPU.map{[["event_id":$0,"trend_id":tid,"revision":1]]} ?? []
                j=["count":events.count,"window_hours":24,"events":events]
            case "native_bol":
                precondition(b["snapshot_sha"] as? String==sha)
                precondition((b["selection"] as? [[String:Any]])?.count==2)
                j=["ok":true,"mode":"lab_persistent","effects_enabled":false,"publication_sent":false,"worker_started":false,"request_id":b["request_id"]!,"state":"queued"]
            case "action":
                let a=b["action"] as! String,p=b["body"] as! [String:Any]
                sent[a]=p;calls.append(a)
                j=["ok":true,"mode":"lab_persistent","effects_enabled":false,"publication_sent":false,"request_id":b["request_id"]!,"trend_id":p["trend_id"] ?? NSNull(),"revision":p["revision"] ?? NSNull(),"id":p["event_id"] ?? NSNull(),"marked_red":p["marked"] ?? true,"marked_at":now,"queued":true,"public_image_visible":p["value"] ?? false,"image_suppressed":p["value"] ?? false]
                if a=="trend_pu" {lastPU=b["request_id"] as? String}
            default:fatalError("unexpected op")
            }
        }
        if let override=statusOverride {status=override;statusOverride=nil}
        return (try JSONSerialization.data(withJSONObject:j),HTTPURLResponse(url:req.url!,statusCode:status,httpVersion:"HTTP/1.1",headerFields:["Content-Type":"application/json"])!)
    },store:store)
    try await c.login(email:"test@example.invalid",password:"local-test-password")
    precondition(saved=="refresh-0" && c.sessionSaved)
    c.clear()
    let restored=try await c.restore();precondition(restored && c.authenticated && saved=="refresh-1" && refreshes==1)
    let r:[String:Any]=["trend_id":tid,"revision":1,"entered_top30_at":entry]
    func mutate(_ path:String,_ fields:[String:Any]) async throws -> [String:Any] {
        let data=try await c.exchange(path,body:r.merging(fields){_,new in new}).0
        return try JSONSerialization.jsonObject(with:data) as! [String:Any]
    }
    let mark=try await mutate("/api/marks",["marked":false]);precondition(mark["marked"] as? Bool==false && mark["marked_at"] is NSNull)
    let pu=try await mutate("/api/publication-count",["event_id":UUID().uuidString.lowercased()]);precondition(pu["count"] as? Int==1)
    let rex=try await mutate("/api/re-explain",["mode":"x","hints":"test clues for research"]);precondition(rex["base_revision"] as? Int==1 && rex["mode"] as? String=="x")
    _=try await mutate("/api/re-explain",[:]);_=try await mutate("/api/incident-rex",["hints":"test clues for incident"])
    _=try await mutate("/api/trend-image-retry",[:]);_=try await mutate("/api/image-visibility",["scope":"public","visible":true]);_=try await mutate("/api/image-visibility",["scope":"both","hidden":true])
    for (a,value) in [("red",true),("published",false),("suppress",false)] {let data=try await c.exchange("/api/news-master-action",body:["id":nid,"action":a,"value":value]).0;let j=try JSONSerialization.jsonObject(with:data) as! [String:Any];precondition(j["action"] as? String==a)}
    precondition(sent.count==11)
    _=try await c.exchange("/api/marks");_=try await c.exchange("/api/publication-count");_=try await c.exchange("/api/news-master-publications");_=try await c.exchange("/api/news-master?q=prueba&page=1")
    let state=try await c.bulletin(selection:[tid:1,"trv2-"+String(format:"%024x",2):1],requestID:UUID());precondition(state=="queued")
    let image=try await c.trendImage(path:"/api/image/"+tid+"?revision=1")
    precondition(image.0.count==100_000)
    let newsPhoto=try await c.newsImage(eventID:nid,verifiedAt:now)
    precondition(newsPhoto.0.count==100_000)
    let count=calls.count
    do {_=try await c.trendImage(path:"https://example.invalid/api/image/"+tid+"?revision=1");fatalError("foreign image host accepted")}catch V2SupabaseNativeClient.Failure.unsupported{}
    do {_=try await c.trendImage(path:"/api/image/"+tid+"?revision=999");fatalError("old image revision accepted")}catch V2SupabaseNativeClient.Failure.staleRanking{}
    do {_=try await c.exchange("/api/marks",body:r.merging(["revision":999,"marked":true]){_,new in new});fatalError("stale accepted")}catch V2SupabaseNativeClient.Failure.staleRanking{}
    do {_=try await c.exchange("/api/manual-image-ticket",body:r);fatalError("unknown accepted")}catch V2SupabaseNativeClient.Failure.unsupported{}
    do {_=try await c.exchange("https://example.invalid/api/news-master");fatalError("foreign host accepted")}catch V2SupabaseNativeClient.Failure.unsupported{}
    do {_=try await c.newsImage(eventID:"https://example.invalid/",verifiedAt:now);fatalError("foreign news identity accepted")}catch V2SupabaseNativeClient.Failure.invalidResponse{}
    do {_=try await c.newsImage(eventID:nid,verifiedAt:"invalid");fatalError("invalid news version accepted")}catch V2SupabaseNativeClient.Failure.invalidResponse{}
    precondition(calls.count==count)
    statusOverride=401
    do {_=try await c.exchange("/api/marks");fatalError("unauth accepted")}catch V2SupabaseNativeClient.Failure.unauthorized{}
    precondition(!c.authenticated && saved=="refresh-1")
    let restoredAgain=try await c.restore();precondition(restoredAgain && saved=="refresh-2")
    await c.logout();precondition(saved==nil && !c.authenticated)
    let afterLogout=try await c.restore();precondition(!afterLogout)
    print("PASS: native login verification, 11 action mappings, read contracts, BOL, stale revision, unsupported endpoints, foreign host, session invalidation, persisted refresh rotation and logout")
 }
}
