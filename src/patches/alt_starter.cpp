#include "PlayerWork.hpp"
#include "DpData.hpp"
#include "logger.hpp"

// ============================================================================
// Custom Starter Pokémon IDs
// Change these constants to set your three custom starters.
//
// Slot 0 (replaces Turtwig/Grass)  — Player picks left
// Slot 1 (replaces Chimchar/Fire)  — Player picks middle
// Slot 2 (replaces Piplup/Water)   — Player picks right
//
// NOTE: These are source-level defaults only. The actual starter values
// are patched at build time via the .slpatch system (IPS patches in the
// main NSO). The tool at tools/lumi_exefs_editor.py patches these values
// in the IPS file without needing a rebuild.
// ============================================================================
const int32_t STARTER_0_ID = 387;  // Turtwig
const int32_t STARTER_1_ID = 390;  // Chimchar
const int32_t STARTER_2_ID = 393;  // Piplup

// Type IDs for the rival starter type display
const int32_t TYPE_GRASS = 0xB;
const int32_t TYPE_FIRE  = 0x9;
const int32_t TYPE_WATER = 0xA;

// ---------------------------------------------------------------------------
// Player's starter — returns the Pokémon ID for the player's chosen slot
// ---------------------------------------------------------------------------
int32_t PlayerWork::get_defaultPokeNo(MethodInfo *method)
{
    socket_log_initialize();
    DPData::MYSTATUS_o *status = PlayerWork::get_playerStatus(method);
    int32_t choice = status->fields.defaultPokeType;

    switch (choice)
    {
        case 0:  return STARTER_0_ID;
        case 1:  return STARTER_1_ID;
        case 2:  return STARTER_2_ID;
        default: return STARTER_0_ID;
    }
}

// ---------------------------------------------------------------------------
// Rival's starter — follows the type triangle
//   Player picks 0 → Rival gets 1
//   Player picks 1 → Rival gets 2
//   Player picks 2 → Rival gets 0
// ---------------------------------------------------------------------------
int32_t PlayerWork::get_rivalPokeNo(MethodInfo *method)
{
    socket_log_initialize();
    DPData::MYSTATUS_o *status = PlayerWork::get_playerStatus(method);
    int32_t choice = status->fields.defaultPokeType;

    switch (choice)
    {
        case 0:  return STARTER_1_ID;
        case 1:  return STARTER_2_ID;
        case 2:  return STARTER_0_ID;
        default: return STARTER_1_ID;
    }
}

// ---------------------------------------------------------------------------
// Rival's starter type — returns the type ID for the rival's Pokémon
//   Player picks Grass (0)  → Rival gets Fire  (0x9)
//   Player picks Fire  (1)  → Rival gets Water (0xA)
//   Player picks Water (2)  → Rival gets Grass (0xB)
// ---------------------------------------------------------------------------
int32_t PlayerWork::get_rivalPokeType(MethodInfo *method)
{
    socket_log_initialize();
    DPData::MYSTATUS_o *status = PlayerWork::get_playerStatus(method);
    int32_t choice = status->fields.defaultPokeType;

    switch (choice)
    {
        case 0:  return TYPE_FIRE;
        case 1:  return TYPE_WATER;
        case 2:  return TYPE_GRASS;
        default: return TYPE_FIRE;
    }
}

// ---------------------------------------------------------------------------
// Support character's starter — follows the type triangle
//   Player picks 0 → Support gets 2
//   Player picks 1 → Support gets 0
//   Player picks 2 → Support gets 1
// ---------------------------------------------------------------------------
int32_t PlayerWork::get_supportPokeNo(MethodInfo *method)
{
    socket_log_initialize();
    DPData::MYSTATUS_o *status = PlayerWork::get_playerStatus(method);
    int32_t choice = status->fields.defaultPokeType;

    switch (choice)
    {
        case 0:  return STARTER_2_ID;
        case 1:  return STARTER_0_ID;
        case 2:  return STARTER_1_ID;
        default: return STARTER_2_ID;
    }
}

// ---------------------------------------------------------------------------
// Demo_Starters_SelectPoke — called when cursor moves in starter selection.
// Reads the cursor position from the Demo_Gosanke object and could play
// the correct Pokémon cry. Currently a no-op — the correct Pokémon will
// still be given to the player regardless of the cry sound.
//
// Object layout (IL2CPP):
//   offset 0x00: klass*   (8 bytes)
//   offset 0x08: monitor* (8 bytes)
//   offset 0x10: DemoBase::Fields  (~0xEC bytes)
//   offset 0xFC: Demo_Gosanke::Fields (inherits DemoBase)
//     - nowCursolPosIndex at offset 0xFC within Fields
//     → full offset from __this = 0x10 + 0xFC = 0x10C
// ---------------------------------------------------------------------------
void Demo_Starters_SelectPoke(void *__this)
{
    // nowCursolPosIndex at offset 0x10C from the Demo_Gosanke object start
    int32_t cursor = *(int32_t *)((uint8_t *)__this + 0x10C);

    (void)cursor; // Available for future cry playback implementation

    // TODO: Play correct Pokémon cry using:
    //   int32_t monsNo = (cursor==0)?STARTER_0_ID:(cursor==1)?STARTER_1_ID:STARTER_2_ID;
    //   Use Audio::AudioManager to play the cry event for monsNo
}

// ---------------------------------------------------------------------------
// Wrapper functions for .slpatch redirection
// NOTE: get_defaultPokeType and get_supportPokeType are NOT declared in
// PlayerWork.hpp, so they're implemented directly as wrappers (not class
// methods).
// ---------------------------------------------------------------------------
int32_t PlayerWork_get_defaultPokeNo(MethodInfo *method)
{
    return PlayerWork::get_defaultPokeNo(method);
}

int32_t PlayerWork_get_defaultPokeType(MethodInfo *method)
{
    socket_log_initialize();
    DPData::MYSTATUS_o *status = PlayerWork::get_playerStatus(method);
    return status->fields.defaultPokeType;
}

int32_t PlayerWork_get_rivalPokeNo(MethodInfo *method)
{
    return PlayerWork::get_rivalPokeNo(method);
}

int32_t PlayerWork_get_rivalPokeType(MethodInfo *method)
{
    return PlayerWork::get_rivalPokeType(method);
}

int32_t PlayerWork_get_supportPokeNo(MethodInfo *method)
{
    return PlayerWork::get_supportPokeNo(method);
}

int32_t PlayerWork_get_supportPokeType(MethodInfo *method)
{
    socket_log_initialize();
    DPData::MYSTATUS_o *status = PlayerWork::get_playerStatus(method);
    int32_t choice = status->fields.defaultPokeType;

    switch (choice)
    {
        case 0:  return 2;
        case 1:  return 0;
        case 2:  return 1;
        default: return 2;
    }
}
