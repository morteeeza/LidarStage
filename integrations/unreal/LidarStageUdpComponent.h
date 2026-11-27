#pragma once

#include "CoreMinimal.h"
#include "Components/ActorComponent.h"
#include "LidarStageUdpComponent.generated.h"

class FSocket;

USTRUCT(BlueprintType)
struct FLidarStageTouch
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category = "LidarStage")
    int32 Id = 0;

    UPROPERTY(BlueprintReadOnly, Category = "LidarStage")
    int32 LogicalId = 1;

    UPROPERTY(BlueprintReadOnly, Category = "LidarStage")
    FString State = TEXT("ACTIVE");

    UPROPERTY(BlueprintReadOnly, Category = "LidarStage")
    FString EventType = TEXT("touch_move");

    UPROPERTY(BlueprintReadOnly, Category = "LidarStage")
    FVector2D NormPos = FVector2D(0.5f, 0.5f);

    UPROPERTY(BlueprintReadOnly, Category = "LidarStage")
    FVector2D CanvasNormPos = FVector2D(0.5f, 0.5f);

    UPROPERTY(BlueprintReadOnly, Category = "LidarStage")
    FVector2D StageMeters = FVector2D::ZeroVector;

    UPROPERTY(BlueprintReadOnly, Category = "LidarStage")
    FVector2D Millimeters = FVector2D::ZeroVector;

    UPROPERTY(BlueprintReadOnly, Category = "LidarStage")
    FVector2D VelocityMps = FVector2D::ZeroVector;

    UPROPERTY(BlueprintReadOnly, Category = "LidarStage")
    float SpeedMps = 0.0f;

    UPROPERTY(BlueprintReadOnly, Category = "LidarStage")
    float Confidence = 1.0f;

    UPROPERTY(BlueprintReadOnly, Category = "LidarStage")
    float DwellSec = 0.0f;

    UPROPERTY(BlueprintReadOnly, Category = "LidarStage")
    FIntPoint ScreenPixel = FIntPoint::ZeroValue;
};

DECLARE_DYNAMIC_MULTICAST_DELEGATE_OneParam(FLidarTouchDelegate, const FLidarStageTouch&, Touch);
DECLARE_DYNAMIC_MULTICAST_DELEGATE_ThreeParams(FLidarFrameDelegate, const TArray<FLidarStageTouch>&, Touches, float, OutputHz, float, SensorHz);

/**
 * High-Speed LidarStage UDP Receiver Component for Unreal Engine 5.
 * Auto-decodes LSTP Binary v1 (32B header + 80B/touch) and Compact JSON on UDP :9000.
 * Requires "Sockets", "Networking", and "Json" modules in Build.cs.
 */
UCLASS(ClassGroup = (LidarStage), meta = (BlueprintSpawnableComponent))
class ULidarStageUdpComponent : public UActorComponent
{
    GENERATED_BODY()

public:
    ULidarStageUdpComponent();

    UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LidarStage|Network")
    int32 UdpPort = 9000;

    UPROPERTY(BlueprintReadOnly, Category = "LidarStage|Status")
    TArray<FLidarStageTouch> ActiveTouches;

    UPROPERTY(BlueprintReadOnly, Category = "LidarStage|Status")
    float MeasuredOutputHz = 0.0f;

    UPROPERTY(BlueprintReadOnly, Category = "LidarStage|Status")
    float SensorHz = 0.0f;

    UPROPERTY(BlueprintReadOnly, Category = "LidarStage|Status")
    int32 PacketsReceived = 0;

    UPROPERTY(BlueprintAssignable, Category = "LidarStage|Events")
    FLidarFrameDelegate OnTouchesUpdated;

    UPROPERTY(BlueprintAssignable, Category = "LidarStage|Events")
    FLidarTouchDelegate OnTouchDown;

    UPROPERTY(BlueprintAssignable, Category = "LidarStage|Events")
    FLidarTouchDelegate OnTouchUp;

protected:
    virtual void BeginPlay() override;
    virtual void EndPlay(const EEndPlayReason::Type EndPlayReason) override;

public:
    virtual void TickComponent(float DeltaTime, ELevelTick TickType, FActorComponentTickFunction* ThisTickFunction) override;

private:
    FSocket* ListenSocket = nullptr;
    TArray<uint8> RxBuffer;
    TMap<int32, FLidarStageTouch> PrevTouchMap;

    void StartUdpSocket();
    void StopUdpSocket();
    void ParsePacket(const uint8* Data, int32 BytesRead);
    void ParseLstpBinary(const uint8* Data, int32 BytesRead);
    void ParseJsonPacket(const FString& JsonStr);
};
