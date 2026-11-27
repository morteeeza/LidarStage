#include "LidarStageUdpComponent.h"
#include "Sockets.h"
#include "SocketSubsystem.h"
#include "Common/UdpSocketBuilder.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"
#include "Dom/JsonObject.h"

#pragma pack(push, 1)
namespace
{
    struct FLstpHeader
    {
        char Magic[4];
        uint8 Version;
        uint8 Flags;
        uint16 TouchCount;
        uint32 Seq;
        uint64 TimestampUs;
        uint16 OutputFpsX10;
        uint16 SensorHzX10;
        uint16 CanvasW;
        uint16 CanvasH;
        int16 OffsetX;
        int16 OffsetY;
    };

    struct FLstpTouch
    {
        uint32 Id;
        uint16 LogicalId;
        uint8 State;
        uint8 EventType;
        float NormX;
        float NormY;
        float CanvasNormX;
        float CanvasNormY;
        float StageX;
        float StageY;
        float MmX;
        float MmY;
        float Vx;
        float Vy;
        float Speed;
        float Confidence;
        float DwellSec;
        float RadiusM;
        int32 ScreenX;
        int32 ScreenY;
        int32 CanvasX;
        int32 CanvasY;
    };

    static const TCHAR* LstpStateName(uint8 S)
    {
        switch (S)
        {
            case 0: return TEXT("NEW");
            case 1: return TEXT("CONFIRMING");
            case 2: return TEXT("ACTIVE");
            case 3: return TEXT("PREDICTED");
            case 4: return TEXT("LOST");
            default: return TEXT("ENDED");
        }
    }

    static const TCHAR* LstpEventName(uint8 E)
    {
        switch (E)
        {
            case 1: return TEXT("touch_down");
            case 2: return TEXT("touch_move");
            case 3: return TEXT("touch_up");
            default: return TEXT("touch_move");
        }
    }
}
#pragma pack(pop)

ULidarStageUdpComponent::ULidarStageUdpComponent()
{
    PrimaryComponentTick.bCanEverTick = true;
    RxBuffer.SetNumUninitialized(32768);
}

void ULidarStageUdpComponent::BeginPlay()
{
    Super::BeginPlay();
    StartUdpSocket();
}

void ULidarStageUdpComponent::EndPlay(const EEndPlayReason::Type EndPlayReason)
{
    StopUdpSocket();
    Super::EndPlay(EndPlayReason);
}

void ULidarStageUdpComponent::StartUdpSocket()
{
    StopUdpSocket();
    ListenSocket = FUdpSocketBuilder(TEXT("LidarStageUdpListener"))
        .AsNonBlocking()
        .AsReusable()
        .BoundToPort(UdpPort)
        .WithReceiveBufferSize(262144);

    if (!ListenSocket)
    {
        UE_LOG(LogTemp, Error, TEXT("[LidarStage] Failed to bind UDP port %d"), UdpPort);
    }
}

void ULidarStageUdpComponent::StopUdpSocket()
{
    if (ListenSocket)
    {
        ListenSocket->Close();
        ISocketSubsystem::Get(PLATFORM_SOCKETSUBSYSTEM)->DestroySocket(ListenSocket);
        ListenSocket = nullptr;
    }
}

void ULidarStageUdpComponent::TickComponent(float DeltaTime, ELevelTick TickType, FActorComponentTickFunction* ThisTickFunction)
{
    Super::TickComponent(DeltaTime, TickType, ThisTickFunction);
    if (!ListenSocket) return;

    uint32 PendingSize = 0;
    int32 LastBytesRead = 0;
    bool bGotPacket = false;

    // Drain queued UDP packets so we always render the newest lowest-latency state
    while (ListenSocket->HasPendingData(PendingSize))
    {
        int32 BytesRead = 0;
        if (ListenSocket->Recv(RxBuffer.GetData(), RxBuffer.Num() - 1, BytesRead) && BytesRead > 0)
        {
            LastBytesRead = BytesRead;
            bGotPacket = true;
            PacketsReceived++;
        }
        else
        {
            break;
        }
    }

    if (bGotPacket)
    {
        ParsePacket(RxBuffer.GetData(), LastBytesRead);
    }
}

void ULidarStageUdpComponent::ParsePacket(const uint8* Data, int32 BytesRead)
{
    if (BytesRead >= (int32)sizeof(FLstpHeader) &&
        Data[0] == 'L' && Data[1] == 'S' && Data[2] == 'T' && Data[3] == 'P')
    {
        ParseLstpBinary(Data, BytesRead);
    }
    else
    {
        RxBuffer[BytesRead] = 0;
        FString JsonStr = FString(UTF8_TO_TCHAR(reinterpret_cast<const char*>(Data)));
        ParseJsonPacket(JsonStr);
    }

    // Diff touch lifecycle events for Blueprints / Niagara triggers
    TSet<int32> CurrentIds;
    for (const FLidarStageTouch& T : ActiveTouches)
    {
        CurrentIds.Add(T.Id);
        if (!PrevTouchMap.Contains(T.Id))
        {
            OnTouchDown.Broadcast(T);
        }
    }
    for (const auto& Pair : PrevTouchMap)
    {
        if (!CurrentIds.Contains(Pair.Key))
        {
            OnTouchUp.Broadcast(Pair.Value);
        }
    }
    PrevTouchMap.Empty(ActiveTouches.Num());
    for (const FLidarStageTouch& T : ActiveTouches)
    {
        PrevTouchMap.Add(T.Id, T);
    }

    OnTouchesUpdated.Broadcast(ActiveTouches, MeasuredOutputHz, SensorHz);
}

void ULidarStageUdpComponent::ParseLstpBinary(const uint8* Data, int32 BytesRead)
{
    FLstpHeader Hdr{};
    FMemory::Memcpy(&Hdr, Data, sizeof(FLstpHeader));
    MeasuredOutputHz = Hdr.OutputFpsX10 * 0.1f;
    SensorHz = Hdr.SensorHzX10 * 0.1f;

    const int32 MaxPossible = (BytesRead - (int32)sizeof(FLstpHeader)) / (int32)sizeof(FLstpTouch);
    const int32 Cnt = FMath::Min((int32)Hdr.TouchCount, MaxPossible);

    ActiveTouches.Reset(Cnt);
    const uint8* Ptr = Data + sizeof(FLstpHeader);
    for (int32 i = 0; i < Cnt; ++i)
    {
        FLstpTouch Rec{};
        FMemory::Memcpy(&Rec, Ptr, sizeof(FLstpTouch));
        Ptr += sizeof(FLstpTouch);

        if (Rec.State == 5 || Rec.EventType == 3) continue; // Handled via PrevTouchMap OnTouchUp diff

        FLidarStageTouch Out;
        Out.Id = (int32)Rec.Id;
        Out.LogicalId = (int32)Rec.LogicalId;
        Out.State = LstpStateName(Rec.State);
        Out.EventType = LstpEventName(Rec.EventType);
        Out.NormPos = FVector2D(Rec.NormX, Rec.NormY);
        Out.CanvasNormPos = FVector2D(Rec.CanvasNormX, Rec.CanvasNormY);
        Out.StageMeters = FVector2D(Rec.StageX, Rec.StageY);
        Out.Millimeters = FVector2D(Rec.MmX, Rec.MmY);
        Out.VelocityMps = FVector2D(Rec.Vx, Rec.Vy);
        Out.SpeedMps = Rec.Speed;
        Out.Confidence = Rec.Confidence;
        Out.DwellSec = Rec.DwellSec;
        Out.ScreenPixel = FIntPoint(Rec.ScreenX, Rec.ScreenY);
        ActiveTouches.Add(MoveTemp(Out));
    }
}

void ULidarStageUdpComponent::ParseJsonPacket(const FString& JsonStr)
{
    TSharedPtr<FJsonObject> Root;
    TSharedRef<TJsonReader<>> Reader = TJsonReaderFactory<>::Create(JsonStr);
    if (!FJsonSerializer::Deserialize(Reader, Root) || !Root.IsValid()) return;

    double FpsVal = 0.0, SensVal = 0.0;
    if (Root->TryGetNumberField(TEXT("fps"), FpsVal)) MeasuredOutputHz = (float)FpsVal;
    if (Root->TryGetNumberField(TEXT("sensor_hz"), SensVal)) SensorHz = (float)SensVal;

    const TArray<TSharedPtr<FJsonValue>>* TouchesArr = nullptr;
    if (!Root->TryGetArrayField(TEXT("touches"), TouchesArr) || !TouchesArr) return;

    ActiveTouches.Reset(TouchesArr->Num());
    for (const TSharedPtr<FJsonValue>& Val : *TouchesArr)
    {
        const TSharedPtr<FJsonObject>* ObjPtr = nullptr;
        if (!Val->TryGetObject(ObjPtr) || !ObjPtr || !ObjPtr->IsValid()) continue;
        const TSharedPtr<FJsonObject>& Obj = *ObjPtr;

        FLidarStageTouch Out;
        Out.Id = Obj->GetIntegerField(TEXT("id"));
        double Lid = 1;
        Obj->TryGetNumberField(TEXT("logical_id"), Lid);
        Out.LogicalId = (int32)Lid;
        Obj->TryGetStringField(TEXT("state"), Out.State);
        Out.NormPos.X = (float)Obj->GetNumberField(TEXT("norm_x"));
        Out.NormPos.Y = (float)Obj->GetNumberField(TEXT("norm_y"));
        double Cnx = Out.NormPos.X, Cny = Out.NormPos.Y;
        Obj->TryGetNumberField(TEXT("canvas_norm_x"), Cnx);
        Obj->TryGetNumberField(TEXT("canvas_norm_y"), Cny);
        Out.CanvasNormPos = FVector2D((float)Cnx, (float)Cny);
        double Sx = 0, Sy = 0, Mx = 0, My = 0, Vx = 0, Vy = 0, Spd = 0, Conf = 1;
        Obj->TryGetNumberField(TEXT("stage_x"), Sx);
        Obj->TryGetNumberField(TEXT("stage_y"), Sy);
        Obj->TryGetNumberField(TEXT("mm_x"), Mx);
        Obj->TryGetNumberField(TEXT("mm_y"), My);
        Obj->TryGetNumberField(TEXT("vx"), Vx);
        Obj->TryGetNumberField(TEXT("vy"), Vy);
        Obj->TryGetNumberField(TEXT("speed"), Spd);
        Obj->TryGetNumberField(TEXT("confidence"), Conf);
        Out.StageMeters = FVector2D((float)Sx, (float)Sy);
        Out.Millimeters = FVector2D((float)Mx, (float)My);
        Out.VelocityMps = FVector2D((float)Vx, (float)Vy);
        Out.SpeedMps = (float)Spd;
        Out.Confidence = (float)Conf;
        ActiveTouches.Add(MoveTemp(Out));
    }
}
